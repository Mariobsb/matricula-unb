"""Importa o calendário de matrícula da SAA/UnB (PDFs públicos, sem login).

Fluxo:
1. lê a página de calendários da SAA e acha os PDFs pelo nome
   (`2027_1_Calend_Mat_Grad_11_12_2026.pdf`, `..._Atv_...`/`..._Ativ_...`);
2. baixa só a versão mais nova de cada (período, tipo), e só se mudou;
3. extrai o texto com pypdf e acha as janelas pelas frases estáveis
   ("Solicitação de Matrícula de 07h do dia 24/02 até 23h59 do dia 01/03/2027");
4. valida (ordem das fases, datas plausíveis) e grava
   `dados/calendarios/<periodo>.json` com `conferido: false` — a GUI pede para
   o usuário conferir antes de o robô agir sozinho com essas datas.

O ano escrito no PDF não é confiável (o de 2027.1 diz "01/03/2026" numa linha):
o ano de cada data é deduzido pela proximidade com o início das aulas.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DIR = RAIZ / "dados" / "calendarios"
DIR_PDF = DIR / "pdf"          # fora do git
DIR_TXT = DIR / "texto"        # texto extraído: depuração e fixture de teste
PAGINA = "https://saa.unb.br/calendario-academico-graduacao/"
_UA = {"User-Agent": "Mozilla/5.0 (matricula-bot; leitura do calendario publico)"}

_RE_PDF = re.compile(
    r'https://saa\.unb\.br/wp-content/uploads/[^"\'\s<>]+?/'
    r'((\d{4})_(\d)_Calend_(Mat|Matricula|Ativ|Atv)_Grad_'
    r'(\d{2})_(\d{2})_(\d{2,4})(?:_v(\d+))?\.pdf)', re.I)


# ------------------------------------------------------------- descoberta
def listar(html: str) -> dict[tuple[str, str], dict]:
    """{(periodo, 'mat'|'atv'): {url, nome, versao}} — a versão mais nova."""
    melhor: dict[tuple[str, str], dict] = {}
    for m in _RE_PDF.finditer(html):
        nome, ano, sem, tipo, dd, mm, aa, v = m.groups()
        aa = int(aa) + (2000 if len(aa) == 2 else 0)
        try:
            dv = date(aa, int(mm), int(dd))
        except ValueError:
            continue
        chave = (f"{ano}.{sem}", "mat" if tipo.lower().startswith("mat") else "atv")
        item = {"url": m.group(0), "nome": nome,
                "versao": dv.isoformat() + (f"v{v}" if v else ""),
                "_ord": (dv, int(v or 0))}
        if chave not in melhor or item["_ord"] > melhor[chave]["_ord"]:
            melhor[chave] = item
    for it in melhor.values():
        it.pop("_ord", None)
    return melhor


def texto_pdf(caminho: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(caminho)).pages)


# ------------------------------------------------------------- extração
def _norm(txt: str) -> str:
    t = unicodedata.normalize("NFKD", txt)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", t)      # "10 /03" -> "10/03"
    return t


_H = r"(\d{1,2})h(\d{2})?"
_D = r"(\d{1,2}/\d{1,2})(?:/(\d{2,4}))?"
_JANELA = r"\s+de\s+" + _H + r"\s+do dia\s+" + _D + r"\s+ate\s+(?:as\s+)?" + _H + r"\s+do dia\s+" + _D
_PONTO = r"\s+ate\s+(?:as\s+)?" + _H + r"\s+do dia\s+" + _D

# tipo -> âncora (o texto da janela vem logo depois)
_ANCORAS_JANELA = {
    "solicitacao": r"solicitacao de matricula\b",
    "rematricula": r"solicitacao de rematricula\b",
    "extraordinaria": r"matricula extraordinaria",
    "retirada": r"retirada de disciplina(?:\(s\)|s)?",
}
_ANCORAS_PONTO = {
    "resultado": r"resultado da matricula",
    "resultado_rematricula": r"resultado da rematricula",
}
_ANCORAS_ATE = {
    "trancamento_parcial": r"trancamento parcial de matricula automatico estudante ate\s+" + _D,
    "trancamento_geral": r"trancamento geral de matricula automatico estudante ate\s+" + _D,
}


def _ref_aulas(t: str) -> tuple[str | None, str | None]:
    m = re.search(r"inicio:\s*" + _D + r"\s*termino:\s*" + _D, t)
    if m:
        return (m.group(1) + "/" + (m.group(2) or ""), m.group(3) + "/" + (m.group(4) or ""))
    a = re.search(_D + r"\s+primeiro dia de aulas", t)
    b = re.search(_D + r"\s+ultimo dia de aulas", t)
    return ((a.group(1) + "/" + (a.group(2) or "")) if a else None,
            (b.group(1) + "/" + (b.group(2) or "")) if b else None)


def _data(dm: str, ref: date) -> date:
    """'24/02' (ano ignorado) -> a data mais perto de `ref`."""
    d, m = (int(x) for x in dm.split("/")[:2])
    cands = []
    for ano in (ref.year - 1, ref.year, ref.year + 1):
        try:
            cands.append(date(ano, m, d))
        except ValueError:
            pass
    return min(cands, key=lambda x: abs((x - ref).days))


def _dt(dm: str, h: str | None, mi: str | None, ref: date) -> str:
    d = _data(dm, ref)
    return datetime(d.year, d.month, d.day, int(h or 0), int(mi or 0)).isoformat(timespec="minutes")


def _ref_padrao(periodo: str) -> date:
    ano, sem = (int(x) for x in periodo.split("."))
    return date(ano, 3, 15) if sem == 1 else date(ano, 8, 10)


def extrair(textos: list[str], periodo: str) -> dict:
    """Janelas a partir do texto de um ou mais PDFs do mesmo período."""
    problemas: list[str] = []
    achado: dict[str, dict] = {}
    ref = _ref_padrao(periodo)
    for txt in textos:                         # 1ª passada: início das aulas
        ini, fim = _ref_aulas(_norm(txt))
        if ini:
            ref = _data(ini, _ref_padrao(periodo))
            achado.setdefault("aulas", {
                "inicio": _dt(ini, None, None, ref),
                "fim": _dt(fim, "23", "59", ref) if fim else None})
            break
    for txt in textos:
        t = _norm(txt)
        cand: dict[str, dict] = {}
        for tipo, anc in _ANCORAS_JANELA.items():
            m = re.search(anc + _JANELA, t)
            if m:
                h1, m1, d1, _a1, h2, m2, d2, _a2 = m.groups()
                cand[tipo] = {"inicio": _dt(d1, h1, m1, ref), "fim": _dt(d2, h2, m2, ref)}
        for tipo, anc in _ANCORAS_PONTO.items():
            m = re.search(anc + _PONTO, t)
            if m:
                h, mi, d, _a = m.groups()
                v = _dt(d, h, mi, ref)
                cand[tipo] = {"inicio": v, "fim": v}
        for tipo, anc in _ANCORAS_ATE.items():
            m = re.search(anc, t)
            if m:
                cand[tipo] = {"inicio": None, "fim": _dt(m.group(1), "23", "59", ref)}
        for tipo, j in cand.items():
            if tipo in achado and achado[tipo] != j:
                problemas.append(f"{tipo}: os PDFs divergem ({achado[tipo]} x {j})")
                continue
            achado.setdefault(tipo, j)
    # trancamento começa quando acaba a extraordinária (como no calendário da SAA)
    base = (achado.get("extraordinaria") or {}).get("fim") or (achado.get("aulas") or {}).get("inicio")
    for tipo in ("trancamento_parcial", "trancamento_geral"):
        if tipo in achado and achado[tipo]["inicio"] is None:
            if base:
                b = datetime.fromisoformat(base)
                achado[tipo]["inicio"] = (b.replace(hour=0, minute=0) + timedelta(days=1)).isoformat(timespec="minutes")
            else:
                achado[tipo]["inicio"] = achado[tipo]["fim"]
    janelas = [{"tipo": k, **v} for k, v in achado.items()]
    janelas.sort(key=lambda j: (j["inicio"] or "", j["tipo"]))
    problemas += validar(janelas, periodo)
    return {"janelas": janelas, "problemas": problemas}


ESSENCIAIS = ("solicitacao", "rematricula", "extraordinaria", "aulas")


def validar(janelas: list[dict], periodo: str) -> list[str]:
    p: list[str] = []
    por = {j["tipo"]: j for j in janelas}
    for t in ESSENCIAIS:
        if t not in por:
            p.append(f"não achei a janela '{t}' no PDF")
    ref = datetime.combine(_ref_padrao(periodo), datetime.min.time())
    for j in janelas:
        for campo in ("inicio", "fim"):
            v = j.get(campo)
            if v and abs((datetime.fromisoformat(v) - ref).days) > 200:
                p.append(f"{j['tipo']}: data fora do semestre ({v})")
        if j.get("inicio") and j.get("fim") and j["inicio"] > j["fim"]:
            p.append(f"{j['tipo']}: início depois do fim")

    def ordem(a, ca, b, cb):
        if a in por and b in por and por[a].get(ca) and por[b].get(cb) and por[a][ca] > por[b][cb]:
            p.append(f"ordem estranha: {a} ({por[a][ca]}) depois de {b} ({por[b][cb]})")
    ordem("solicitacao", "fim", "rematricula", "inicio")
    ordem("solicitacao", "fim", "resultado", "inicio")
    ordem("rematricula", "fim", "extraordinaria", "inicio")
    ordem("extraordinaria", "inicio", "aulas", "fim")
    return p


# ------------------------------------------------------------- rede
def _baixar(url: str, destino: Path) -> str:
    import requests
    r = requests.get(url, headers=_UA, timeout=60)
    r.raise_for_status()
    if r.content[:5] != b"%PDF-":
        raise ValueError("o link não devolveu um PDF")
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    tmp.write_bytes(r.content)
    tmp.replace(destino)
    return hashlib.sha256(r.content).hexdigest()


def importar(periodo: str, itens: dict[str, dict], baixar=_baixar) -> dict:
    """Baixa (se preciso) e extrai os PDFs `itens` {'mat'|'atv': {url,nome,versao}}."""
    textos, fontes = [], []
    for tipo in ("mat", "atv"):
        it = itens.get(tipo)
        if not it:
            continue
        pdf = DIR_PDF / it["nome"]
        sha = hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf.exists() else baixar(it["url"], pdf)
        txt = texto_pdf(pdf)
        DIR_TXT.mkdir(parents=True, exist_ok=True)
        (DIR_TXT / (Path(it["nome"]).stem + ".txt")).write_text(txt, encoding="utf-8")
        textos.append(txt)
        fontes.append({"tipo": tipo, "nome": it["nome"], "url": it["url"],
                       "versao": it["versao"], "sha256": sha})
    r = extrair(textos, periodo)
    return {"periodo": periodo, "fontes": fontes,
            "importado_em": datetime.now().isoformat(timespec="seconds"),
            "conferido": False, "conferido_em": None, **r}


def atualizar(periodos: list[str] | None = None, html: str | None = None,
              baixar=_baixar) -> list[dict]:
    """Confere a página da SAA e reimporta o que tiver versão nova.

    Devolve a lista de mudanças [{periodo, novo, mudou, problemas}]. Sem
    `periodos`, só olha semestres cuja matrícula ainda não acabou (ou, sem
    calendário salvo, a partir do vigente) — não baixa PDF de semestre velho.
    """
    import calendario
    if html is None:
        import requests
        html = requests.get(PAGINA, headers=_UA, timeout=30).text
    achados = listar(html)
    por_per: dict[str, dict] = {}
    for (per, tipo), it in achados.items():
        if periodos is not None and per not in periodos:
            continue
        if periodos is None and not _interessa(per):
            continue
        por_per.setdefault(per, {})[tipo] = it
    mudancas = []
    for per, itens in sorted(por_per.items()):
        atual = calendario.carregar(per)
        vers = {f["tipo"]: f["versao"] for f in (atual or {}).get("fontes", [])}
        if atual and all(vers.get(t) == it["versao"] for t, it in itens.items()):
            continue                           # nada de novo
        novo = importar(per, itens, baixar)
        if atual and atual.get("fonte_manual"):
            # o PDF novo manda, mas as suas correções ficam guardadas para comparar
            novo["janelas_manuais_anteriores"] = atual.get("janelas", [])
            novo["problemas"].append("havia datas preenchidas à mão (guardadas em "
                                     "janelas_manuais_anteriores); confira")
        mudou = not atual or _janelas_sig(atual) != _janelas_sig(novo)
        if atual and not mudou and atual.get("conferido"):
            novo["conferido"] = True           # só mudou a versão, não as datas
            novo["conferido_em"] = atual.get("conferido_em")
        calendario.salvar(novo)
        mudancas.append({"periodo": per, "novo": not atual, "mudou": mudou,
                         "problemas": novo["problemas"]})
    return mudancas


def _interessa(per: str, agora: datetime | None = None) -> bool:
    """Semestre regular cuja matrícula ainda vai acontecer (ou está aberta)."""
    import calendario
    if per.endswith(".4") or per.endswith(".3"):
        return False                           # verão: o robô não planeja
    agora = agora or datetime.now()
    cal = calendario.carregar(per)
    if cal:
        fins = [j["fim"] for j in cal.get("janelas", [])
                if j.get("tipo") in calendario.MATRICULA and j.get("fim")]
        return not fins or max(fins) >= agora.isoformat(timespec="minutes")
    try:
        from turmas import periodo_vigente
        vig = periodo_vigente(sem_rede=True)
    except Exception:  # noqa: BLE001
        vig = (agora.year, 1 if agora.month < 7 else 2)
    return tuple(int(x) for x in per.split(".")) >= tuple(vig)


def _janelas_sig(cal: dict) -> list:
    return sorted((j["tipo"], j.get("inicio"), j.get("fim")) for j in cal.get("janelas", []))


if __name__ == "__main__":
    import json
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(atualizar(sys.argv[1:] or None), ensure_ascii=False, indent=1))
