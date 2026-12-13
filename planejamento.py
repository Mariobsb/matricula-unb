"""Planejamento de matrícula: o que o aluno escolheu, as turmas do semestre e
os arranjos montados pelo motor (`dominio/planejador.py`).

Arquivos (fora do git — são escolhas pessoais):
- dados/planejamento.json     por período: matérias, pesos, travas, "vou passar",
                              preferências, planos salvos (A, B…) e o plano armado;
- dados/professores.json      professores marcados (vetar / evitar);
- dados/cache_componentes.json  fichas públicas (unidade, CH, pré/co-requisito).

Regras que vêm do levantamento da SAA:
- equivalência NÃO libera pré-requisito: o pré-requisito é conferido pelo
  código exato; se só fecha por equivalência, vira aviso (o SIGAA pode recusar);
- matéria em curso só conta como pré-requisito se o aluno marcar "vou passar",
  e a turma fica "condicional";
- CH por semestre: o regulamento da Mecatrônica deve dar 225h–420h (não
  confirmado) — vira aviso, não regra.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import turmas as tm
from dominio import docentes, expressoes, horarios, planejador

RAIZ = Path(__file__).resolve().parent
ARQ = RAIZ / "dados" / "planejamento.json"
ARQ_PROF = RAIZ / "dados" / "professores.json"
ARQ_COMP = RAIZ / "dados" / "cache_componentes.json"
CH_AVISO = 420          # provável máximo do regulamento (não confirmado)
_COD = re.compile(r"[A-Z]{2,5}\d{3,5}")
_lock = threading.RLock()

PREFS_PADRAO = {"turnos": {"M": 0, "T": 0, "N": 0}, "peso_dias": 1.0,
                "ch_max": None, "ch_min": None}


# ------------------------------------------------------------- arquivos
def _ler(p: Path, padrao):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return copy.deepcopy(padrao)


def _gravar(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _int(v, lo=None, hi=None):
    try:
        n = int(float(str(v).replace("h", "").strip()))
    except (TypeError, ValueError, OverflowError):
        return None
    if lo is not None and n < lo:
        return None
    if hi is not None and n > hi:
        return None
    return n


def _limpa_materias(lista) -> list[dict]:
    out, vistos = [], set()
    for m in lista or []:
        if not isinstance(m, dict):
            continue
        cod = str(m.get("codigo", "")).strip().upper()
        if not _COD.fullmatch(cod) or cod in vistos:
            continue
        vistos.add(cod)
        trav = str(m.get("travada") or "").strip()
        out.append({"codigo": cod,
                    "peso": min(3, max(1, _int(m.get("peso")) or 2)),
                    "preciso": bool(m.get("preciso")),
                    "travada": trav[:8] or None,
                    "excluidas": sorted({str(x).strip()[:8] for x in (m.get("excluidas") or [])
                                         if str(x).strip()})})
    return out[:30]


def _limpa_prefs(p) -> dict:
    p = p if isinstance(p, dict) else {}
    t = p.get("turnos") if isinstance(p.get("turnos"), dict) else {}
    try:
        pd = float(p.get("peso_dias", 1.0))
    except (TypeError, ValueError):
        pd = 1.0
    if pd != pd or pd in (float("inf"), float("-inf")):     # NaN / infinito
        pd = 1.0
    return {"turnos": {k: max(-1, min(1, _int(t.get(k)) or 0)) for k in "MTN"},
            "peso_dias": max(0.0, min(3.0, pd)),
            "ch_max": _int(p.get("ch_max"), 15, 900),
            "ch_min": _int(p.get("ch_min"), 0, 900)}


def estado(periodo: str) -> dict:
    d = _ler(ARQ, {})
    e = (d.get("periodos") or {}).get(periodo) or {}
    return {"materias": _limpa_materias(e.get("materias")),
            "vou_passar": {str(k).upper(): bool(v) for k, v in (e.get("vou_passar") or {}).items()},
            "prefs": _limpa_prefs(e.get("prefs")),
            "planos": e.get("planos") if isinstance(e.get("planos"), dict) else {},
            "armado": e.get("armado") if isinstance(e.get("armado"), dict) else None}


def _gravar_estado(periodo: str, est: dict) -> dict:
    with _lock:
        d = _ler(ARQ, {})
        d.setdefault("periodos", {})[periodo] = est
        _gravar(ARQ, d)
    return est


def atualizar(periodo: str, parcial: dict) -> dict:
    """Grava só o que a GUI edita: matérias, 'vou passar' e preferências."""
    if not isinstance(parcial, dict):
        raise ValueError("pedido inválido")
    with _lock:
        est = estado(periodo)
        if "materias" in parcial:
            est["materias"] = _limpa_materias(parcial["materias"])
        if isinstance(parcial.get("vou_passar"), dict):
            est["vou_passar"] = {str(k).upper(): bool(v) for k, v in parcial["vou_passar"].items()
                                 if _COD.fullmatch(str(k).upper())}
        if "prefs" in parcial:
            est["prefs"] = _limpa_prefs(parcial["prefs"])
        return _gravar_estado(periodo, est)


# ------------------------------------------------------------- professores
def professores() -> list[dict]:
    d = _ler(ARQ_PROF, {"lista": []})
    return [p for p in d.get("lista", []) if isinstance(p, dict)
            and p.get("nivel") in ("vetar", "evitar") and len(docentes.normalizar(p.get("nome", ""))) >= 3]


def salvar_professores(lista) -> list[dict]:
    out, vistos = [], set()
    for p in lista or []:
        if not isinstance(p, dict):
            continue
        nome = re.sub(r"\s+", " ", str(p.get("nome", ""))).strip()[:80]
        k = docentes.normalizar(nome)
        if len(k) < 3 or k in vistos or p.get("nivel") not in ("vetar", "evitar"):
            continue
        vistos.add(k)
        out.append({"nome": nome, "nivel": p["nivel"], "obs": str(p.get("obs") or "")[:200]})
    with _lock:
        _gravar(ARQ_PROF, {"lista": out})
    return out


def marcados() -> dict[str, str]:
    return {p["nome"]: p["nivel"] for p in professores()}


# ------------------------------------------------------------- fichas e unidades
def unidade_id(texto: str | None) -> str | None:
    """'DEPTO ENGENHARIA ELETRICA - BRASÍLIA - 11.01.01.11.03' -> '443'."""
    if not texto:
        return None
    from dominio import catalogo
    alvo = docentes.normalizar(re.sub(r"\s*-\s*[\d.]+\s*$", "", texto))
    for k, v in (catalogo.deptos() or {}).items():
        if docentes.normalizar(v) == alvo:
            return str(k)
    return None


def componente(cod: str, rede: bool = True) -> dict | None:
    cache = _ler(ARQ_COMP, {})
    if cod in cache:
        return cache[cod]
    if not rede:
        return None
    import prereq
    info = prereq.consultar(cod)
    if not info:
        return None
    item = {"nome": info.get("nome_completo") or info.get("nome") or "",
            "unidade": info.get("unidade") or "", "depto": unidade_id(info.get("unidade")),
            "ch": _int(info.get("ch")), "pre": info.get("pre") or "",
            "co": info.get("co") or "", "tipo": info.get("tipo_componente") or ""}
    with _lock:
        cache = _ler(ARQ_COMP, {})
        cache[cod] = item
        _gravar(ARQ_COMP, cache)
    return item


def depto_de(cod: str, rede: bool = True) -> str | None:
    from orquestrador import DEPTO_POR_PREFIXO
    d = DEPTO_POR_PREFIXO.get(cod[:3].upper())
    if d:
        return d
    c = componente(cod, rede)
    return (c or {}).get("depto")


# ------------------------------------------------------------- turmas
_cache_turmas: dict[tuple, tuple] = {}
TTL_TURMAS = 600


def turmas_depto(dep: str, per: tuple[int, int], rede: bool = True,
                 tentativas: int = 4, espera: float = 1.0) -> tuple[list[dict], bool]:
    """(linhas, ok). ok=False só quando todas as tentativas falharam — 'o SIGAA
    disse que não há turma' é ok=True com lista vazia."""
    k = (dep, tuple(per))
    c = _cache_turmas.get(k)
    if c and (time.time() - c[0] < TTL_TURMAS or not rede):
        return c[1], True
    if not rede:
        return [], False
    for n in range(tentativas):
        try:
            linhas, vazio = tm._buscar_bruto(dep, "G", *per)
            if linhas or vazio:
                _cache_turmas[k] = (time.time(), linhas)
                return linhas, True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(espera * (n + 1))
    return [], False


def turmas_da_materia(linhas: list[dict], cod: str) -> list[planejador.Turma]:
    """Une linhas repetidas da mesma turma (horário e docentes somados)."""
    por: dict[str, planejador.Turma] = {}
    for r in linhas:
        if r.get("codigo") != cod:
            continue
        num = (r.get("turma") or "").strip()
        if not num:
            continue
        h = (r.get("horario") or "").strip()
        ds = docentes.separar(r.get("docente") or "")
        if num in por:
            t = por[num]
            if h and h not in t.horario:
                t.horario = (t.horario + " " + h).strip()
            t.docentes += [d for d in ds if d not in t.docentes]
            if t.ofertadas is None:
                t.ofertadas = r.get("ofertadas")
        else:
            por[num] = planejador.Turma(cod, num, h, ds, r.get("ofertadas"), r.get("local") or "")
    return sorted(por.values(), key=lambda t: t.turma)


# ------------------------------------------------------------- aluno projetado
def _vigente() -> tuple[int, int]:
    try:
        return tm.periodo_vigente(sem_rede=True)
    except Exception:  # noqa: BLE001
        return (0, 0)


def projecao(aluno, est: dict, per: tuple[int, int]) -> dict:
    """O que conta como cumprido no semestre `per`.

    Para um semestre futuro, as matérias em curso marcadas "vou passar" contam
    (padrão: todas). No próprio semestre vigente, em curso é em curso.
    """
    futuro = tuple(per) > tuple(_vigente())
    vp = {c: est["vou_passar"].get(c, True) for c in aluno.cursando} if futuro else {}
    passa = {c for c, ok in vp.items() if ok}
    exato = set(aluno.aprovadas) | passa
    eq = set(aluno.cumpridas) | passa
    for c in passa:
        eq |= set(aluno.componente_equivalente(c))
    return {"futuro": futuro, "vou_passar": vp, "passa": passa, "exato": exato, "eq": eq}


def _em_curso_por(aluno, cod: str) -> list[str]:
    """As matérias EM CURSO que fazem `cod` contar como cursando: ela mesma ou a
    matéria em curso da qual `cod` é equivalente (o 'vou passar' é dessas)."""
    if cod in aluno.cursando:
        return [cod]
    return [b for b, eqs in (aluno.equivalencias or {}).items()
            if b in aluno.cursando and cod in eqs]


def _bloqueia_cursando(aluno, cod: str, proj: dict) -> bool:
    """Em curso bloqueia o plano, salvo se o semestre é futuro e você marcou que
    NÃO vai passar em todas as matérias em curso que a cobrem (aí pode refazer)."""
    if not proj["futuro"]:
        return True
    bases = _em_curso_por(aluno, cod)
    return not bases or any(proj["vou_passar"].get(b, True) for b in bases)


def _avaliar(cod, expr, aluno, proj) -> tuple[str | None, list[str]]:
    """(bloqueio, avisos) de pré-requisito para a projeção."""
    if not expr or expr.strip() in ("-", "--"):
        return None, []
    r1 = expressoes.analisar(expr, proj["exato"])
    if r1["ok"]:
        if proj["passa"] and not expressoes.analisar(expr, set(aluno.aprovadas))["ok"]:
            dep = sorted(c for c in r1["codigos"] if c in proj["passa"])
            return None, ["condicional: depende de passar em " + (", ".join(dep) or "matéria em curso")]
        return None, []
    if expressoes.analisar(expr, proj["eq"])["ok"]:
        return None, ["pré-requisito só fecha por equivalência — o SIGAA pode recusar"]
    return "falta pré-requisito: " + ", ".join(r1["faltam"] or ["?"]), []


def _nodes(grafo) -> dict:
    return {n["id"]: n for n in (grafo or {}).get("nodes", []) if n.get("id")}


def preparar(periodo: str, aluno, grafo, est: dict, profs: dict | None = None,
             rede: bool = True) -> tuple[list[planejador.Materia], dict, list[str]]:
    per = tm.ler_periodo(periodo)
    if not per:
        raise ValueError("período inválido")
    profs = profs if profs is not None else marcados()
    nodes = _nodes(grafo)
    proj = projecao(aluno, est, per)
    deps = {m["codigo"]: depto_de(m["codigo"], rede) for m in est["materias"]}
    linhas_dep: dict[str, tuple[list, bool]] = {}
    for dep in sorted({d for d in deps.values() if d}):
        linhas_dep[dep] = turmas_depto(dep, per, rede)
    mats, info = [], {}
    for m in est["materias"]:
        cod = m["codigo"]
        node = nodes.get(cod) or {}
        comp = componente(cod, rede=rede and not node) or {}
        dep = deps.get(cod)
        linhas, ok = linhas_dep.get(dep, ([], False)) if dep else ([], False)
        ts = turmas_da_materia(linhas, cod)
        nome = node.get("name") or comp.get("nome") or next(
            (r.get("disciplina") for r in linhas if r.get("codigo") == cod), "")
        ch = _int(node.get("hours")) or comp.get("ch") or 0
        tipo = node.get("tipo") or "eletiva"
        bloqueio, avisos = None, []
        st = aluno.status(cod)
        if st and st.startswith("aprovada"):
            bloqueio = f"você já tem ({st})"
        elif st and st.startswith("cursando") and _bloqueia_cursando(aluno, cod, proj):
            bloqueio = ("você está cursando agora" + (" e marcou 'vou passar'" if proj["futuro"] else ""))
        else:
            bloqueio, avisos = _avaliar(cod, node.get("prereq_expr") or comp.get("pre"), aluno, proj)
        if not dep and not bloqueio:
            bloqueio = "não achei a unidade desta matéria (o código está certo?)"
        if tipo != "obrigatoria":
            avisos.append(f"{tipo}: na 1ª etapa, quem tem como obrigatória passa na frente")
        if not ch:
            avisos.append("carga horária desconhecida (conta 0h)")
        cos = set(aluno.corequisitos_de(cod)) | set(_COD.findall(comp.get("co") or ""))
        # co-requisito cumprido, ou em curso no próprio semestre vigente (como no
        # Aluno.corequisito_satisfeito), não precisa entrar junto
        coreqs = sorted(c for c in cos if c != cod and c not in proj["eq"]
                        and not (not proj["futuro"] and (aluno.status(c) or "").startswith("cursando")))
        eqg = aluno.componente_equivalente(cod)
        mat = planejador.Materia(
            cod, nome, ch, m["peso"], m["preciso"], m["travada"], set(m["excluidas"]), tipo, ts,
            consulta_falhou=bool(dep) and not ok, bloqueio=bloqueio, avisos=avisos,
            grupo=min(eqg) if len(eqg) > 1 else None, coreqs=coreqs)
        mats.append(mat)
        info[cod] = {
            "nome": nome, "ch": ch, "tipo": tipo, "depto": dep, "bloqueio": bloqueio,
            "avisos": avisos, "coreqs": coreqs, "consulta_ok": ok, "nivel": node.get("level"),
            "turmas": [{"turma": t.turma, "horario": t.horario, "humano": horarios.humano(t.horario),
                        "docentes": t.docentes, "ofertadas": t.ofertadas, "local": t.local,
                        "prof": docentes.nivel(t.docentes, profs)[0],
                        "proibido": horarios.proibido(t.horario, aluno.horarios_proibidos)}
                       for t in ts]}
    nomes = set()
    for linhas, _ok in linhas_dep.values():
        for r in linhas:
            nomes.update(docentes.separar(r.get("docente") or ""))
    return mats, info, sorted(nomes)


# ------------------------------------------------------------- montagem
_ultimo: dict[str, dict] = {}       # período -> último resultado (para salvar/armar)


def _ganho_fn(aluno, grafo, proj):
    if not grafo:
        return None
    import integralizacao
    base = copy.deepcopy(aluno.dados)
    base["cursando"] = {c: {} for c in proj["passa"]}
    try:
        b = integralizacao.calcular(base, grafo, incluir_cursando=True)
    except Exception:  # noqa: BLE001
        return None

    def ganho(cods: list[str]) -> dict | None:
        d = copy.deepcopy(base)
        d["cursando"] = {**d["cursando"], **{c: {} for c in cods}}
        try:
            r = integralizacao.calcular(d, grafo, incluir_cursando=True)
        except Exception:  # noqa: BLE001
            return None
        return {"horas": r["integralizado"] - b["integralizado"],
                "pp": round(r["percentual"] - b["percentual"], 1),
                "percentual": r["percentual"]}
    return ganho


def montar(periodo: str, aluno, grafo, rede: bool = True, est: dict | None = None) -> dict:
    est = est or estado(periodo)
    per = tm.ler_periodo(periodo)
    profs = marcados()
    mats, info, docs = preparar(periodo, aluno, grafo, est, profs, rede)
    proj = projecao(aluno, est, per)
    p = est["prefs"]
    pref = planejador.Preferencias(
        turnos=p["turnos"], peso_dias=p["peso_dias"], ch_max=p["ch_max"], ch_min=p["ch_min"],
        professores=profs, proibidos=aluno.horarios_proibidos,
        fixos=({} if proj["futuro"] else dict(aluno.grade)))
    res = planejador.montar(mats, pref)
    ganho = _ganho_fn(aluno, grafo, proj)
    for i, a in enumerate(res["arranjos"]):
        a["id"] = i
        if a["ch"] > CH_AVISO:
            a["avisos"].append(f"{a['ch']}h passa de {CH_AVISO}h, o máximo provável do regulamento "
                               f"(confira antes)")
        a["ganho"] = ganho(a["materias"]) if ganho else None
    out = {"periodo": periodo, "montagem": uuid.uuid4().hex[:10],
           "gerado_em": datetime.now().isoformat(timespec="seconds"),
           "resultado": res, "materias": info, "docentes_oferta": docs,
           "futuro": proj["futuro"], "vou_passar": proj["vou_passar"]}
    _ultimo[periodo] = out
    return out


def sugerir(periodo: str, aluno, grafo, rede: bool = True) -> list[dict]:
    """Matérias do curso que você ainda não tem e cujo pré-requisito fecha."""
    per = tm.ler_periodo(periodo)
    est = estado(periodo)
    proj = projecao(aluno, est, per)
    no_plano = {m["codigo"] for m in est["materias"]}
    cands = []
    for cod, n in _nodes(grafo).items():
        if cod in no_plano:
            continue
        st = aluno.status(cod)
        if st and (st.startswith("aprovada") or _bloqueia_cursando(aluno, cod, proj)):
            continue
        bloq, av = _avaliar(cod, n.get("prereq_expr"), aluno, proj)
        if bloq:
            continue
        cands.append((cod, n, av))
    deps = {cod: depto_de(cod, rede=False) for cod, _n, _a in cands}
    ofer: dict[str, set] = {}
    ok_dep: dict[str, bool] = {}
    for dep in sorted({d for d in deps.values() if d}):
        linhas, ok = turmas_depto(dep, per, rede)
        ok_dep[dep] = ok
        ofer[dep] = {r.get("codigo") for r in linhas}
    out = []
    for cod, n, av in cands:
        dep = deps.get(cod)
        ofertada = (cod in ofer.get(dep, set())) if dep and ok_dep.get(dep) else None
        out.append({"codigo": cod, "nome": n.get("name", ""), "ch": _int(n.get("hours")) or 0,
                    "tipo": n.get("tipo") or "", "nivel": n.get("level"), "ofertada": ofertada,
                    "avisos": av})
    out.sort(key=lambda x: (x["ofertada"] is False, x["tipo"] != "obrigatoria",
                            x["nivel"] or 99, x["codigo"]))
    return out


# ------------------------------------------------------------- planos salvos e armado
def _resumo_arranjo(a: dict) -> dict:
    return {"turmas": [{k: t.get(k) for k in ("codigo", "nome", "turma", "horario", "humano", "local",
                                                "docentes", "tipo", "ch", "travada", "reservas")}
                       for t in a.get("turmas", [])],
            "dias": a.get("dias"), "ch": a.get("ch"), "avisos": a.get("avisos", []),
            "materias": a.get("materias", [])}


def salvar_plano(periodo: str, nome: str, idx: int, montagem: str | None = None) -> dict:
    nome = str(nome or "").strip().upper()[:1]
    if not nome.isalpha():
        raise ValueError("nome do plano: uma letra (A, B, C…)")
    ult = _ultimo.get(periodo)
    if montagem and (ult or {}).get("montagem") != montagem:
        raise ValueError("os arranjos mudaram desde que você os viu — confira e salve de novo")
    arr = (ult or {}).get("resultado", {}).get("arranjos", [])
    if not isinstance(idx, int) or not 0 <= idx < len(arr):
        raise ValueError("arranjo não encontrado — monte os arranjos de novo")
    with _lock:
        est = estado(periodo)
        est["planos"][nome] = {**_resumo_arranjo(arr[idx]), "nome": nome,
                               "salvo_em": datetime.now().isoformat(timespec="seconds")}
        return _gravar_estado(periodo, est)


def remover_plano(periodo: str, nome: str) -> dict:
    with _lock:
        est = estado(periodo)
        est["planos"].pop(str(nome).upper(), None)
        if est["armado"] and est["armado"].get("nome") == str(nome).upper():
            est["armado"] = None
        return _gravar_estado(periodo, est)


def itens_em_ordem(plano: dict) -> list[dict]:
    """Ordem de execução: obrigatórias primeiro (é onde a prioridade do SIGAA
    ajuda), depois optativas/eletivas; em cada grupo, por código."""
    ts = plano.get("turmas", [])
    return sorted(ts, key=lambda t: (t.get("tipo") != "obrigatoria", t.get("codigo", "")))


def armar(periodo: str, nome: str, conta: str | None = None) -> dict:
    """Arma o plano para a extraordinária, preso à CONTA que armou: com outra
    conta ativa na abertura, o robô não executa."""
    if not conta:
        raise ValueError("nenhuma conta ativa: escolha a conta antes de armar")
    with _lock:
        est = estado(periodo)
        plano = est["planos"].get(str(nome).upper())
        if not plano:
            raise ValueError("salve o arranjo como plano antes de armar")
        itens = []
        for t in itens_em_ordem(plano):
            itens.append({"codigo": t["codigo"], "nome": t.get("nome", ""), "tipo": t.get("tipo"),
                          "turmas": [t["turma"]] + [r["turma"] for r in (t.get("reservas") or [])],
                          "horarios": {t["turma"]: t.get("horario", ""),
                                       **{r["turma"]: r.get("horario", "") for r in (t.get("reservas") or [])}}})
        est["armado"] = {"nome": plano["nome"], "periodo": periodo, "itens": itens,
                         "conta": str(conta),
                         "armado_em": datetime.now().isoformat(timespec="seconds")}
        return _gravar_estado(periodo, est)


def marcar_executado(periodo: str, chave: str) -> None:
    """Registra no próprio plano que ele já rodou (segunda trava, além do
    estado do calendário)."""
    with _lock:
        est = estado(periodo)
        if est["armado"]:
            est["armado"]["executado"] = chave
            est["armado"]["executado_em"] = datetime.now().isoformat(timespec="seconds")
            _gravar_estado(periodo, est)


def desarmar(periodo: str) -> dict:
    with _lock:
        est = estado(periodo)
        est["armado"] = None
        return _gravar_estado(periodo, est)


def armado_de(periodo: str) -> dict | None:
    return estado(periodo).get("armado")


def resumo_para_alerta(periodo: str) -> str:
    """'Plano A: ENE0304 T01, ENM0203 T02' — para os alertas de prazo."""
    est = estado(periodo)
    plano = est.get("armado") or (est["planos"].get("A") if est["planos"] else None) \
        or (next(iter(est["planos"].values())) if est["planos"] else None)
    if not plano:
        if est["materias"]:
            return f"Você tem {len(est['materias'])} matéria(s) no planejamento, mas nenhum plano salvo."
        return ""
    if "itens" in plano:
        partes = [f"{i['codigo']} T{i['turmas'][0]}" for i in plano["itens"]]
    else:
        partes = [f"{t['codigo']} T{t['turma']}" for t in itens_em_ordem(plano)]
    return f"Plano {plano.get('nome', '?')}: " + ", ".join(partes) + "."
