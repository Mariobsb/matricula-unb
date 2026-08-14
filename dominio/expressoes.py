"""Parser das expressoes de pre-requisito do SIGAA: '( ( A E B ) OU C )'.

Os avaliadores antigos tratavam tudo como E — errado para fichas com OU
(ex.: ENM0164 pede 'ENM0163 OU ENM0120 OU ENM0203'). Aqui a logica booleana
e resolvida de verdade; se o texto nao parsear, cai no comportamento antigo
(exigir todos os codigos), que e o lado conservador.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[A-Z]{2,5}\d{3,5}|E(?![A-Z0-9])|OU|\(|\)")
_CODIGO = re.compile(r"^[A-Z]{2,5}\d{3,5}$")

# AST: str (codigo) | ('E', [filhos]) | ('OU', [filhos]) | True (sem exigencia)


def _tokens(texto: str) -> list[str]:
    return _TOKEN.findall((texto or "").upper())


def parse(texto: str) -> tuple[object, bool]:
    """Devolve (ast, parse_ok). Texto vazio/'-' -> (True, True)."""
    toks = _tokens(texto)
    if not toks or not any(_CODIGO.match(t) for t in toks):
        return True, True
    pos = 0

    def espiar():
        return toks[pos] if pos < len(toks) else None

    def comer(t=None):
        nonlocal pos
        atual = espiar()
        if atual is None or (t is not None and atual != t):
            raise ValueError(f"esperava {t!r}, veio {atual!r}")
        pos += 1
        return atual

    def fator():
        t = espiar()
        if t == "(":
            comer("(")
            e = expr()
            comer(")")
            return e
        if t and _CODIGO.match(t):
            return comer()
        raise ValueError(f"token inesperado {t!r}")

    def termo():
        filhos = [fator()]
        while espiar() == "E":
            comer("E")
            filhos.append(fator())
        return filhos[0] if len(filhos) == 1 else ("E", filhos)

    def expr():
        filhos = [termo()]
        while espiar() == "OU":
            comer("OU")
            filhos.append(termo())
        return filhos[0] if len(filhos) == 1 else ("OU", filhos)

    try:
        ast = expr()
        if pos != len(toks):
            raise ValueError("sobrou token")
        return ast, True
    except ValueError:
        # fallback conservador: exigir todos os codigos citados (E puro)
        cods = [t for t in toks if _CODIGO.match(t)]
        return ("E", cods) if len(cods) > 1 else (cods[0] if cods else True), False


def codigos(ast) -> set[str]:
    if ast is True:
        return set()
    if isinstance(ast, str):
        return {ast}
    _, filhos = ast
    out: set[str] = set()
    for f in filhos:
        out |= codigos(f)
    return out


def avaliar(ast, cumpridas: set[str]) -> bool:
    if ast is True:
        return True
    if isinstance(ast, str):
        return ast in cumpridas
    op, filhos = ast
    if op == "E":
        return all(avaliar(f, cumpridas) for f in filhos)
    return any(avaliar(f, cumpridas) for f in filhos)


def analisar(texto: str, cumpridas: set[str]) -> dict:
    """Resumo pronto para exibir: ok, faltam (só o que impede), parse_ok."""
    ast, parse_ok = parse(texto)
    ok = avaliar(ast, cumpridas)
    faltam = sorted(codigos(ast) - cumpridas) if not ok else []
    return {"ok": ok, "faltam": faltam, "parse_ok": parse_ok,
            "codigos": sorted(codigos(ast))}
