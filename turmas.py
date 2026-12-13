"""Consulta a lista PUBLICA de turmas do SIGAA/UnB (nao exige login).

Serve para voce escolher os alvos com antecedencia e ter os codigos exatos na
mao antes das 10h. Escolher turma no calor do momento e o que mais custa tempo.

    python turmas.py --listar-deptos
    python turmas.py --depto 673
    python turmas.py --depto 673 --filtro "CIC00"
    python turmas.py --depto 673 --json alvos.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from common import UA, log

URL = "https://sigaa.unb.br/sigaa/public/turmas/listar.jsf"


def nova_sessao() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9",
    })
    return s


def campos_do_form(html: str) -> tuple[dict, str]:
    """Extrai os campos do formTurma, incluindo o ViewState e o botao Buscar.

    Os ids `j_id_jsp_*` sao gerados pelo JSF e mudam entre versoes, entao sao
    lidos da pagina em vez de fixados no codigo.
    """
    sopa = BeautifulSoup(html, "lxml")
    form = sopa.find("form", id="formTurma") or sopa.find("form")
    if not form:
        raise RuntimeError("formTurma nao encontrado na pagina publica")
    dados, botao = {}, ""
    for el in form.find_all(["input", "select", "textarea"]):
        nome = el.get("name")
        if not nome:
            continue
        tipo = (el.get("type") or "").lower()
        if tipo == "submit":
            if (el.get("value") or "").strip().lower() == "buscar":
                botao = nome
            continue
        if el.name == "select":
            sel = el.find("option", selected=True) or el.find("option")
            dados[nome] = sel.get("value", "") if sel else ""
        else:
            dados[nome] = el.get("value", "")
    return dados, botao


def listar_deptos(html: str) -> list[tuple[str, str]]:
    sopa = BeautifulSoup(html, "lxml")
    sel = sopa.find("select", attrs={"name": re.compile("inputDepto")})
    if not sel:
        return []
    return [(o.get("value", ""), o.get_text(strip=True))
            for o in sel.find_all("option") if o.get("value", "0") != "0"]


# ------------------------------------------------------------- período letivo
# Antes o período era fixo em 2026.2 no código inteiro. Em dezembro o 2026.2
# está acabando e a oferta de 2027.1 já está publicada, mas o robô não a via.
#
# VIGENTE = o que o próprio SIGAA traz pré-selecionado na consulta pública. É
#   também o semestre da tela de matrícula (extraordinária) do SIGAA.
# ALVO    = onde procurar turmas novas: o próximo regular, se a oferta dele já
#   saiu, senão o vigente (ou o que o usuário fixar na Config).
#
# REGRA DE SEGURANÇA: o atuador escolhe a turma pelo NÚMERO na tela de matrícula
# do SIGAA, que é sempre do semestre vigente. Então só pode AGIR (matricular,
# ensaio, trocar) uma tarefa cujo semestre seja o vigente CONFIRMADO pelo SIGAA
# — nunca uma estimativa. Uma tarefa de 2027.1 vigia e avisa desde já, e passa
# a poder agir quando 2027.1 virar o vigente. Ver checar_semestre_de_acao().
RAIZ = Path(__file__).resolve().parent
_PREF_PERIODO = RAIZ / "dados" / "periodo.json"
_VIGENTE_LIDO = RAIZ / "dados" / "periodo_vigente.json"   # último vigente LIDO do SIGAA
_LEGADO = "2026.2"                 # período em que as tarefas antigas foram criadas
_TTL_S = 6 * 3600                  # leitura boa vale 6 h
_TTL_FALHA_S = 60                  # falha de rede: não repete antes de 1 min
# para AGIR, a última confirmação do vigente só vale por 3 h quando o SIGAA não
# responde (a abertura da matrícula derruba o servidor por ~1 h; mais que isso,
# pode ter virado o semestre no meio — e aí o número da turma é de outro).
_FALLBACK_ACAO_S = 3 * 3600
_cache_per: dict[str, tuple[float, object]] = {}
_lock_arq = threading.Lock()
_RE_PER = re.compile(r"^(20\d\d)\.([1-4])$")


def fmt_periodo(ano: int, periodo: int) -> str:
    return f"{ano}.{periodo}"


def ler_periodo(txt) -> tuple[int, int] | None:
    """'2027.1' -> (2027, 1). Qualquer outra coisa (inclusive número) -> None."""
    if not isinstance(txt, str):
        return None
    m = _RE_PER.match(txt.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def _plausivel(p: tuple[int, int] | None) -> bool:
    return bool(p) and abs(p[0] - datetime.now().year) <= 1


def proximo_regular(ano: int, periodo: int) -> tuple[int, int]:
    """1 -> 2 do mesmo ano; 2 (ou férias 3/4) -> 1 do ano seguinte."""
    return (ano, 2) if periodo == 1 else (ano + 1, 1)


def _guardado(chave: str, fn):
    """Cache: resultado bom por 6 h; falha (None) por 1 min."""
    agora = time.time()
    c = _cache_per.get(chave)
    if c and agora - c[0] < (_TTL_S if c[1] is not None else _TTL_FALHA_S):
        return c[1]
    v = fn()
    _cache_per[chave] = (agora, v)
    return v


def _vigente_do_form(dados: dict) -> tuple[int, int] | None:
    ano = next((v for k, v in dados.items() if k.endswith("inputAno")), "")
    per = next((v for k, v in dados.items() if k.endswith("inputPeriodo")), "")
    p = ler_periodo(f"{ano}.{per}")
    return p if _plausivel(p) else None


def _registrar_vigente(p: tuple[int, int]) -> None:
    """Guarda uma leitura CONFIRMADA (memória + disco; disco no máx. 1x/10 min
    se não mudou)."""
    agora = time.time()
    antes = _cache_per.get("vigente")
    _cache_per["vigente"] = (agora, p)
    _cache_per.pop("vigente_falha", None)
    g = _cache_per.get("vigente_gravado_em")
    if not antes or antes[1] != p or not g or agora - g[0] > 600:
        _cache_per["vigente_gravado_em"] = (agora, None)
        _gravar_vigente(p)


def _ler_vigente_sigaa(timeout: float) -> tuple[int, int] | None:
    try:
        s = nova_sessao()
        s.get("https://sigaa.unb.br/sigaa/public/home.jsf", timeout=timeout)
        dados, _ = campos_do_form(s.get(URL, timeout=timeout).text)
        return _vigente_do_form(dados)
    except Exception:  # noqa: BLE001
        return None


def _gravar_vigente(p: tuple[int, int]) -> None:
    try:
        with _lock_arq:
            _VIGENTE_LIDO.parent.mkdir(parents=True, exist_ok=True)
            _VIGENTE_LIDO.write_text(json.dumps(
                {"vigente": fmt_periodo(*p),
                 "lido_em": datetime.now().isoformat(timespec="seconds")}),
                encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _vigente_gravado() -> tuple[tuple[int, int], float] | None:
    """(período, epoch da leitura) do disco, ou None."""
    try:
        with _lock_arq:
            d = json.loads(_VIGENTE_LIDO.read_text(encoding="utf-8"))
        p = ler_periodo(d.get("vigente"))
        quando = datetime.fromisoformat(d.get("lido_em", "")).timestamp()
        return (p, quando) if _plausivel(p) else None
    except Exception:  # noqa: BLE001
        return None


def periodo_vigente_confirmado(max_idade_s: float = _TTL_S, timeout: float = 40,
                               sem_rede: bool = False,
                               max_idade_fallback_s: float | None = None
                               ) -> tuple[int, int] | None:
    """Vigente LIDO do SIGAA — nunca estimado. Usa a leitura em memória se tiver
    menos de max_idade_s; senão lê de novo (com timeout). Toda busca de turmas
    também renova a leitura (o formulário traz o vigente pré-selecionado). Se a
    leitura falhar, vale a última confirmada (memória ou disco) — para EXIBIR,
    sem limite; para AGIR, só se tiver menos de max_idade_fallback_s.
    None = sem confirmação aceitável."""
    agora = time.time()
    c = _cache_per.get("vigente")
    if c and agora - c[0] < max_idade_s:
        return c[1]
    f = _cache_per.get("vigente_falha")
    if not sem_rede and not (f and agora - f[0] < _TTL_FALHA_S):
        p = _ler_vigente_sigaa(timeout)
        if p:
            _registrar_vigente(p)
            return p
        _cache_per["vigente_falha"] = (agora, None)
    c = _cache_per.get("vigente")          # uma busca de turmas pode ter renovado
    candidatos = [(c[1], c[0])] if c else []
    g = _vigente_gravado()
    if g:
        candidatos.append(g)
    if not candidatos:
        return None
    p, quando = max(candidatos, key=lambda x: x[1])   # a leitura mais recente
    if max_idade_fallback_s is not None and agora - quando > max_idade_fallback_s:
        return None
    return p


def periodo_vigente(sem_rede: bool = False) -> tuple[int, int]:
    """Vigente para EXIBIR e escolher onde procurar turmas. Sem confirmação do
    SIGAA, estima pelo calendário civil — por isso NUNCA use para decidir agir
    (use checar_semestre_de_acao)."""
    p = periodo_vigente_confirmado(sem_rede=sem_rede)
    if p:
        return p
    hoje = datetime.now()
    return (hoje.year, 1 if hoje.month <= 6 else 2)


def checar_semestre_de_acao(per: tuple[int, int], max_idade_s: float = 600,
                            timeout: float = 8) -> tuple[bool, str]:
    """(pode_agir, motivo). Só age quem é do semestre vigente CONFIRMADO: a tela
    de matrícula do SIGAA seleciona a turma pelo número, no semestre vigente."""
    vig = periodo_vigente_confirmado(max_idade_s, timeout,
                                     max_idade_fallback_s=_FALLBACK_ACAO_S)
    if vig is None:
        return False, ("não consegui confirmar no SIGAA qual é o semestre vigente "
                       "(nas últimas 3 h)")
    if tuple(per) != tuple(vig):
        return False, (f"a turma é de {fmt_periodo(*per)}, mas a matrícula do SIGAA "
                       f"é do semestre vigente ({fmt_periodo(*vig)})")
    return True, ""


def oferta_publicada(ano: int, periodo: int) -> bool:
    """Há turmas publicadas nesse período? Testa unidades que sempre ofertam
    (Matemática e Engenharia Elétrica). Resposta guardada por 6 h; falha de
    rede por 1 min (e conta como 'não sei' -> False, sem virar regra)."""
    def testar():
        vazios = 0
        for dep in ("518", "443"):
            for _ in range(3):            # a consulta falha em silêncio às vezes
                try:
                    linhas, vazio_ok = _buscar_bruto(dep, "G", ano, periodo)
                except Exception:  # noqa: BLE001
                    continue
                if linhas:
                    return True
                if vazio_ok:
                    vazios += 1
                    break
                time.sleep(1.2)
        # só conclui "não publicada" se o SIGAA DISSE isso nas duas unidades
        return False if vazios == 2 else None
    return bool(_guardado(f"oferta:{ano}.{periodo}", testar))


def preferencia_periodo() -> str:
    """'auto' ou um período fixo como '2027.1' (escolhido na Config)."""
    try:
        v = json.loads(_PREF_PERIODO.read_text(encoding="utf-8")).get("periodo", "auto")
        return v if v == "auto" or ler_periodo(v) else "auto"
    except Exception:  # noqa: BLE001
        return "auto"


def salvar_preferencia_periodo(valor) -> str:
    valor = valor if (valor == "auto" or ler_periodo(valor)) else "auto"
    _PREF_PERIODO.parent.mkdir(parents=True, exist_ok=True)
    _PREF_PERIODO.write_text(json.dumps({"periodo": valor}), encoding="utf-8")
    return valor


def periodo_alvo(pref: str | None = None) -> tuple[int, int]:
    """Período onde procurar turmas para NOVAS consultas e tarefas."""
    fixo = ler_periodo(pref if pref is not None else preferencia_periodo())
    if fixo:
        return fixo
    vig = periodo_vigente()
    prox = proximo_regular(*vig)
    return prox if oferta_publicada(*prox) else vig


def periodo_da_tarefa(t: dict) -> tuple[int, int]:
    """Semestre gravado na tarefa (no topo ou no detalhe, que é o que vai para o
    banco). Tarefas criadas antes desta mudança não têm o campo: eram de 2026.2."""
    return (ler_periodo(t.get("periodo"))
            or ler_periodo((t.get("detalhe") or {}).get("periodo"))
            or ler_periodo(_LEGADO))


def info_periodos() -> dict:
    """Resumo para a GUI (rótulos e opções do seletor)."""
    pref = preferencia_periodo()          # lida UMA vez: resumo coerente
    conf = periodo_vigente_confirmado(max_idade_fallback_s=_FALLBACK_ACAO_S)
    vig = conf or periodo_vigente()
    prox = proximo_regular(*vig)
    alvo = periodo_alvo(pref)
    return {"vigente": fmt_periodo(*vig), "vigente_confirmado": bool(conf),
            "proximo": fmt_periodo(*prox),
            "proximo_publicado": oferta_publicada(*prox),
            "alvo": fmt_periodo(*alvo), "preferencia": pref}


def buscar(depto: str, nivel: str = "G", ano: int = 2026, periodo: int = 2,
           tentativas: int = 5) -> list[dict]:
    """Busca com retry: a consulta publica falha em silencio com alguma
    frequencia (devolve a home sem resultado em vez de erro HTTP)."""
    for n in range(1, tentativas + 1):
        try:
            r, vazio_ok = _buscar_bruto(depto, nivel, ano, periodo)
            if r:
                return r
            if vazio_ok:          # o SIGAA disse que não há turmas: não repete
                return []
            log(f"  tentativa {n}/{tentativas}: resposta vazia, repetindo", "aviso")
        except Exception as e:  # noqa: BLE001
            log(f"  tentativa {n}/{tentativas}: {type(e).__name__}: {e}", "aviso")
        time.sleep(1.2 * n)
    return []


# vem como entidade no HTML cru: "N&#227;o foram encontrados resultados"
_SEM_RESULTADO = re.compile(r"N(?:.|&#227;|&atilde;)o foram encontrados resultados", re.I)


def _buscar_uma_vez(depto: str, nivel: str, ano: int, periodo: int) -> list[dict]:
    return _buscar_bruto(depto, nivel, ano, periodo)[0]


def _buscar_bruto(depto: str, nivel: str, ano: int, periodo: int) -> tuple[list[dict], bool]:
    """(turmas, vazio_legitimo). vazio_legitimo=True quando o SIGAA respondeu
    'Não foram encontrados resultados' (período/unidade sem oferta): não adianta
    repetir. Lista vazia sem essa frase = falha silenciosa: vale repetir."""
    s = nova_sessao()
    # o JSF guarda a view na sessao: sem passar pela home antes, o POST cai
    # de volta na pagina publica sem resultado nenhum
    s.get("https://sigaa.unb.br/sigaa/public/home.jsf", timeout=40)
    r = s.get(URL, timeout=40)
    r.raise_for_status()
    dados, botao = campos_do_form(r.text)
    # o formulário vem com o semestre VIGENTE pré-selecionado: cada busca (o
    # vigia faz uma a cada 90 s) renova de graça a confirmação usada para agir
    try:
        p_vig = _vigente_do_form(dados)
        if p_vig:
            _registrar_vigente(p_vig)
    except Exception:  # noqa: BLE001
        pass

    for chave, valor in (("inputNivel", nivel), ("inputDepto", depto),
                         ("inputAno", str(ano)), ("inputPeriodo", str(periodo))):
        for nome in list(dados):
            if nome.endswith(chave):
                dados[nome] = valor
    if botao:
        dados[botao] = "Buscar"

    # NAO enviar o header Origin: o SIGAA rejeita o POST e devolve a home
    # publica silenciosamente (proteccao anti-CSRF).
    r2 = s.post(URL, data=dados, timeout=60, headers={"Referer": URL})
    r2.raise_for_status()
    linhas = parsear_turmas(r2.text)
    return linhas, (not linhas and bool(_SEM_RESULTADO.search(r2.text)))


def parsear_turmas(html: str) -> list[dict]:
    """Le a tabela de resultados.

    O SIGAA agrupa por disciplina: uma linha `agrupador` com "CIC0004 - NOME"
    e, abaixo dela, uma linha por turma. As colunas da turma sao:
    Codigo | Ano-Periodo | Docente | Horario | Vagas Ofertadas | Vagas Ocupadas | Local
    """
    sopa = BeautifulSoup(html, "lxml")
    tabela = sopa.find("table", class_="listagem") or sopa.find("table")
    if not tabela:
        return []

    turmas, cod_atual, nome_atual = [], "", ""
    for tr in tabela.find_all("tr"):
        classes = " ".join(tr.get("class") or [])
        texto = re.sub(r"\s+", " ", tr.get_text(" ", strip=True))

        if "agrupador" in classes or tr.find("span", class_="tituloDisciplina"):
            m = re.match(r"^([A-Z]{2,5}\d{3,5})\s*[-–]\s*(.*)$", texto)
            cod_atual, nome_atual = (m.group(1), m.group(2)) if m else ("", texto)
            continue
        if "linha" not in classes:
            continue

        cols = [re.sub(r"\s+", " ", td.get_text(" ", strip=True))
                for td in tr.find_all("td")]
        if len(cols) < 6:
            continue

        def num(s: str) -> int | None:
            s = (s or "").strip()
            return int(s) if s.isdigit() else None

        ofertadas, ocupadas = num(cols[-3]), num(cols[-2])
        livres = (ofertadas - ocupadas
                  if ofertadas is not None and ocupadas is not None else None)
        turmas.append({
            "codigo": cod_atual,
            "disciplina": nome_atual,
            "turma": cols[0].strip(),
            "docente": cols[2][:160] if len(cols) > 2 else "",
            "horario": cols[3][:240] if len(cols) > 3 else "",
            "ofertadas": ofertadas,
            "ocupadas": ocupadas,
            "livres": livres,
            "local": cols[-1][:30],
        })
    return turmas


def monitorar(depto: str, nivel: str, ano: int, periodo: int,
              filtro: str | None, intervalo: int) -> None:
    """Fica observando as vagas e avisa quando alguma turma abre.

    Util durante a janela da extraordinaria (07 a 14/08): gente desiste de
    disciplina o tempo todo, e a vaga volta para o balcao na hora.
    """
    log(f"Monitorando a cada {intervalo}s. Ctrl+C para parar.", "info")
    anterior: dict[str, int] = {}
    while True:
        turmas = buscar(depto, nivel, ano, periodo)
        if filtro:
            f = filtro.upper()
            turmas = [t for t in turmas
                      if f in t["codigo"].upper() or f in t["disciplina"].upper()]
        agora: dict[str, int] = {}
        for t in turmas:
            chave = f"{t['codigo']} T{t['turma']}"
            agora[chave] = t["livres"] if t["livres"] is not None else -1

        abriram = [k for k, v in agora.items()
                   if v > 0 and anterior.get(k, 0) <= 0 and anterior]
        for k in abriram:
            log(f"*** VAGA ABRIU: {k} -> {agora[k]} livre(s) ***", "ok")
            print("\a", end="", flush=True)   # bipe do terminal

        total = sum(1 for v in agora.values() if v > 0)
        log(f"{datetime.now():%H:%M:%S} - {len(agora)} turmas, "
            f"{total} com vaga livre" + (f" | ABRIRAM: {abriram}" if abriram else ""))
        anterior = agora
        time.sleep(intervalo)


def main() -> int:
    ap = argparse.ArgumentParser(description="Consulta publica de turmas SIGAA/UnB")
    ap.add_argument("--listar-deptos", action="store_true")
    ap.add_argument("--depto", help="id da unidade (veja --listar-deptos)")
    ap.add_argument("--nivel", default="G", help="G=graduacao (padrao)")
    ap.add_argument("--ano", type=int, default=2026)
    ap.add_argument("--periodo", type=int, default=2)
    ap.add_argument("--filtro", help="substring de codigo/nome para filtrar")
    ap.add_argument("--livres", action="store_true",
                    help="mostra apenas turmas com vaga livre")
    ap.add_argument("--json", help="salva o resultado neste arquivo")
    ap.add_argument("--monitor", type=int, metavar="SEG",
                    help="fica vigiando e avisa quando abrir vaga")
    args = ap.parse_args()

    if args.listar_deptos:
        s = nova_sessao()
        html = s.get(URL, timeout=40).text
        deps = listar_deptos(html)
        log(f"{len(deps)} unidades:", "info")
        for vid, nome in deps:
            print(f"  {vid:>6}  {nome}")
        return 0

    if not args.depto:
        ap.error("informe --depto ou --listar-deptos")

    if args.monitor:
        try:
            monitorar(args.depto, args.nivel, args.ano, args.periodo,
                      args.filtro, max(args.monitor, 30))
        except KeyboardInterrupt:
            log("monitor encerrado", "info")
        return 0

    log(f"Buscando turmas: depto={args.depto} nivel={args.nivel} "
        f"{args.ano}.{args.periodo}", "info")
    turmas = buscar(args.depto, args.nivel, args.ano, args.periodo)

    if args.filtro:
        f = args.filtro.upper()
        turmas = [t for t in turmas
                  if f in t["codigo"].upper() or f in t["disciplina"].upper()]
    if args.livres:
        turmas = [t for t in turmas if (t["livres"] or 0) > 0]

    log(f"{len(turmas)} turmas encontradas", "ok")
    print(f"  {'CODIGO':<9} {'T':<4} {'DISCIPLINA':<42} {'VAGAS':>10}  HORARIO")
    print("  " + "-" * 104)
    for t in turmas:
        livres = t["livres"]
        vagas = (f"{livres:>3} livre" + ("s" if livres != 1 else " ")
                 if livres is not None else "     ?    ")
        marca = "  " if (livres or 0) > 0 else "XX"
        print(f"{marca}{t['codigo']:<9} {t['turma']:<4} {t['disciplina'][:42]:<42} "
              f"{vagas:>10}  {t['horario'][:44]}")
    livres_tot = sum(1 for t in turmas if (t["livres"] or 0) > 0)
    log(f"{livres_tot} turma(s) com vaga livre agora", "ok" if livres_tot else "aviso")

    if args.json:
        Path(args.json).write_text(
            json.dumps(turmas, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"salvo em {args.json}", "ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
