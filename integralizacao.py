"""Integralizacao do curso: quanto da carga horaria minima ja foi cumprida.

Regra (SIGAA/UnB), conferida contra o historico oficial de 07/08/2026 do Mario
(2085h obrigatorias e 570h optativas pendentes => 1245/3900h = 31,9%) e por um
recalculo independente a partir das paginas publicas:

    integralizado = min(obrig_cumprida, obrig_total)
                  + min(optativa_cumprida + min(eletiva_cumprida, eletivos_max),
                        optativa_minima)
                  + min(complementar_cumprida, complementar_minima)
    percentual    = integralizado / total_minima

- obrigatoria/optativa: componente da estrutura curricular (direto ou por
  equivalencia — ex.: FDD0006 Introducao ao Direito 1 equivale a FDD0155,
  optativa da Mecatronica).
- eletiva (modulo livre): componente fora da estrutura; conta para o bloco de
  optativas so ate o teto `eletivos_max`. Eletiva sem CH conhecida conta 0h e e
  DEVOLVIDA em `eletivas_sem_ch` (o percentual fica subestimado — a UI avisa).
- Equivalentes contam uma vez so (dentro e fora da estrutura).

Aproveitamentos de estudo vivem em dados_aluno["aproveitamentos"]:
    {"codigo", "ch", "equivale_a", "status": previsto|deferido|indeferido}
"previsto" (ou sem status) so entra quando `incluir_previstos=True` (projecao);
"deferido"/"aprovado" conta sempre; "indeferido" nunca. Entrada malformada e
ignorada (e contada em `ignorados`) — nunca derruba quem chama.
"""

from __future__ import annotations

import re

STATUS_CONTA = {"deferido", "aprovado"}


def _estrutura(grafo: dict) -> dict:
    """codigo -> (tipo, ch). Grafos antigos sem 'tipo': nivel>=1 = obrigatoria."""
    out = {}
    for n in (grafo or {}).get("nodes", []) or []:
        if not isinstance(n, dict) or not n.get("id"):
            continue
        tipo = n.get("tipo") or ("obrigatoria" if (n.get("level") or 0) >= 1 else "optativa")
        out[n["id"]] = (tipo, _int(n.get("hours")) or 0)
    return out


def _int(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        d = re.sub(r"\D", "", str(v))
        return int(d) if d else None


def _equiv(aluno: dict) -> dict:
    eq = (aluno or {}).get("equivalencias")
    if not isinstance(eq, dict):
        return {}
    return {k: [x for x in v if isinstance(x, str)] for k, v in eq.items()
            if isinstance(k, str) and not k.startswith("_") and isinstance(v, list)}


def _equivalentes(cod: str, equivalencias: dict) -> set[str]:
    out = set(equivalencias.get(cod, []))
    for k, vs in equivalencias.items():
        if cod in vs:
            out.add(k)
    return out


def _alvo(cod: str, est: dict, eq: dict, extra=None) -> str | None:
    if cod in est:
        return cod
    for c in sorted(_equivalentes(cod, eq) | set(extra or [])):
        if c in est:
            return c
    return None


def _aproveitamentos(aluno: dict) -> list[dict]:
    """Entradas validas (dict com 'codigo' str); status normalizado."""
    lst = (aluno or {}).get("aproveitamentos")
    out = []
    for a in (lst if isinstance(lst, list) else []):
        if isinstance(a, dict) and isinstance(a.get("codigo"), str) and a["codigo"].strip():
            b = dict(a)
            b["codigo"] = a["codigo"].strip().upper()
            b["status"] = str(a.get("status") or "previsto").strip().lower()
            if not isinstance(b.get("equivale_a"), str):
                b["equivale_a"] = None
            out.append(b)
    return out


def _conta_aproveitamento(st: str, incluir_previstos: bool) -> bool:
    return st in STATUS_CONTA or (incluir_previstos and st == "previsto")


def requisitos_efetivos(grafo: dict, requisitos: dict | None = None) -> dict:
    req = dict(requisitos or (grafo or {}).get("requisitos") or {})
    est = _estrutura(grafo)
    obrig = _int(req.get("obrig_total")) or sum(h for t, h in est.values() if t == "obrigatoria")
    opt = _int(req.get("optativa_minima")) or 0
    comp = _int(req.get("complementar_minima")) or 0
    aae = _int(req.get("aae")) or 0
    total = _int(req.get("total_minima"))
    oficiais = bool(req) and total is not None and req.get("optativa_minima") is not None
    # o total oficial deve fechar com as partes; se nao fechar (ex.: atividade
    # academica especifica que nao modelamos), o % e so uma estimativa.
    consistente = oficiais and total in (obrig + opt + comp, obrig + opt + comp + aae)
    return {"total_minima": total or (obrig + opt + comp),
            "obrig_total": obrig, "optativa_minima": opt,
            "complementar_minima": comp, "aae": aae,
            "eletivos_max": _int(req.get("eletivos_max")) or 0,
            "oficiais": oficiais, "consistente": consistente}


def calcular(aluno: dict, grafo: dict, requisitos: dict | None = None,
             incluir_previstos: bool = False, incluir_cursando: bool = False,
             ch_eletivas: dict | None = None) -> dict:
    aluno = aluno or {}
    req = requisitos_efetivos(grafo, requisitos)
    est = _estrutura(grafo)
    eq = _equiv(aluno)
    vistos: set[str] = set()          # componentes ja contados (estrutura E eletivas)
    soma = {"obrigatoria": 0, "optativa": 0, "complementar": 0, "eletiva": 0}
    detalhe, sem_ch, ignorados = [], [], 0

    def contar(cod, origem, extra=None, ch=None):
        alvo = _alvo(cod, est, eq, extra)
        if alvo:
            if alvo in vistos:
                return
            vistos.add(alvo)
            tipo, h = est[alvo]
            soma[tipo if tipo in soma else "optativa"] += h
            detalhe.append({"codigo": cod, "conta_como": alvo, "tipo": tipo,
                            "ch": h, "origem": origem})
            return
        grupo = {cod} | _equivalentes(cod, eq) | set(extra or [])
        if grupo & vistos:            # mesma eletiva (ou equivalente) ja contada
            return
        vistos.update(grupo)
        h = _int(ch) if ch is not None else _int((ch_eletivas or {}).get(cod))
        if h is None:
            sem_ch.append(cod)
        soma["eletiva"] += h or 0
        detalhe.append({"codigo": cod, "conta_como": None, "tipo": "eletiva",
                        "ch": h, "origem": origem})

    aprov = aluno.get("aprovadas")
    for c in (aprov if isinstance(aprov, list) else []):
        if isinstance(c, str) and c.strip():
            contar(c.strip().upper(), "aprovada")
        else:
            ignorados += 1
    for a in _aproveitamentos(aluno):
        if _conta_aproveitamento(a["status"], incluir_previstos):
            extra = [a["equivale_a"]] if a["equivale_a"] else None
            contar(a["codigo"], f"aproveitamento ({a['status']})", extra, a.get("ch"))
    lst = aluno.get("aproveitamentos")
    ignorados += (len(lst) if isinstance(lst, list) else int(bool(lst))) - len(_aproveitamentos(aluno))
    if incluir_cursando:
        for c in (aluno.get("cursando") or {}):
            if isinstance(c, str):
                contar(c.upper(), "cursando")

    ob = min(soma["obrigatoria"], req["obrig_total"])
    op = min(soma["optativa"] + min(soma["eletiva"], req["eletivos_max"]),
             req["optativa_minima"])
    cp = min(soma["complementar"], req["complementar_minima"])
    integ = ob + op + cp
    return {"requisitos": req, "cumprido": soma, "obrig_contada": ob,
            "optativa_contada": op, "complementar_contada": cp,
            "integralizado": integ,
            "percentual": round(100 * integ / req["total_minima"], 2) if req["total_minima"] else 0.0,
            "eletivas_sem_ch": sem_ch, "ignorados": ignorados, "detalhe": detalhe}


def cenarios(aluno: dict, grafo: dict) -> dict:
    """Os tres numeros que interessam ao aluno + avisos para a UI."""
    hoje = calcular(aluno, grafo)
    prev = calcular(aluno, grafo, incluir_previstos=True)
    proj = calcular(aluno, grafo, incluir_previstos=True, incluir_cursando=True)
    n_prev = sum(1 for a in _aproveitamentos(aluno) if a["status"] == "previsto")

    def resumo(r):
        return {k: r[k] for k in ("integralizado", "percentual", "obrig_contada",
                                  "optativa_contada", "cumprido")}
    req = hoje["requisitos"]
    return {"requisitos": req, "hoje": resumo(hoje),
            "com_previstos": resumo(prev), "projecao_cursando": resumo(proj),
            "n_previstos": n_prev,
            "eletivas_sem_ch": sorted(set(prev["eletivas_sem_ch"])),
            "ignorados": prev["ignorados"],
            # sem requisitos oficiais (ou que nao fecham) => % e so estimativa
            "estimativa": not (req["oficiais"] and req["consistente"])}


def _incluidos(aluno: dict, incluir_previstos: bool) -> list[str]:
    aprov = (aluno or {}).get("aprovadas")
    base = [c.strip().upper() for c in (aprov if isinstance(aprov, list) else [])
            if isinstance(c, str) and c.strip()]
    for a in _aproveitamentos(aluno):
        if _conta_aproveitamento(a["status"], incluir_previstos):
            base.append(a["codigo"])
            if a["equivale_a"]:
                base.append(a["equivale_a"].strip().upper())
    return list(dict.fromkeys(base))


def concluidas(aluno: dict, incluir_previstos: bool = True) -> list[str]:
    """Codigos que contam como cumpridos (aprovadas + aproveitamentos + seus
    equivalentes) — usado para semear o fluxograma de QUALQUER curso."""
    eq = _equiv(aluno)
    out = _incluidos(aluno, incluir_previstos)
    for c in list(out):
        for e in sorted(_equivalentes(c, eq)):
            if e not in out:
                out.append(e)
    return out


def previstas(aluno: dict) -> list[str]:
    """Codigos que so estao cumpridos por aproveitamento PREVISTO (nao deferido):
    o fluxograma os mostra diferentes de 'cursada', para nao enganar."""
    oficiais = set(concluidas(aluno, incluir_previstos=False))
    return [c for c in concluidas(aluno, incluir_previstos=True) if c not in oficiais]


def grupos_equivalencia(aluno: dict) -> list[list[str]]:
    """Grupos (fecho) de codigos equivalentes — o fluxograma conta cada grupo
    uma vez so na metrica (senao dois nos equivalentes somariam em dobro)."""
    eq = _equiv(aluno)
    pai: dict[str, str] = {}

    def raiz(x):
        while pai.setdefault(x, x) != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x
    for k, vs in eq.items():
        for v in vs:
            pai[raiz(k)] = raiz(v)
    for a in _aproveitamentos(aluno):
        if a["equivale_a"]:
            pai[raiz(a["codigo"])] = raiz(a["equivale_a"].strip().upper())
    grupos: dict[str, list[str]] = {}
    for x in list(pai):
        grupos.setdefault(raiz(x), []).append(x)
    return [sorted(g) for g in grupos.values() if len(g) > 1]
