"""Nomes de docentes: normalização, separação e casamento.

O SIGAA lista o docente da turma como texto livre, às vezes com vários:
"ARTUR NOGUEIRA DE SAO JOSE (60h)" ou "FULANO DE TAL (30h), CICLANO (30h)".
O aluno marca professores com o nome que lembra ("Artur São José"). O
casamento é por palavras (sem acento, sem "de/da/do"), e nome só parecido vira
sugestão — nunca é aplicado sozinho.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

_PARTICULAS = {"de", "da", "do", "das", "dos", "e", "d"}
_CARGA = re.compile(r"\s*\(\s*\d+\s*h\s*\)\s*", re.I)


def normalizar(nome: str) -> str:
    t = _CARGA.sub(" ", nome or "")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(nome: str) -> frozenset[str]:
    return frozenset(w for w in normalizar(nome).split() if w not in _PARTICULAS)


def separar(texto: str) -> list[str]:
    """Texto do SIGAA -> nomes de exibição (sem a carga horária)."""
    if not texto:
        return []
    partes = re.split(r"\s*\(\s*\d+\s*h\s*\)\s*[,;/]?\s*|\s*[;\n]\s*|\s*,\s*", texto)
    out, vistos = [], set()
    for p in partes:
        p = re.sub(r"\s+", " ", p or "").strip(" -,")
        k = normalizar(p)
        if len(k) >= 3 and k not in vistos:
            vistos.add(k)
            out.append(p)
    return out


def casa(marcado: str, docente: str) -> bool:
    """O nome que o aluno marcou é este docente?

    Igual (sem acento/partículas) ou todas as palavras marcadas aparecem no
    nome do SIGAA, com pelo menos 2 palavras (1 palavra só casa se for o nome
    inteiro), para "Artur" não pegar todo Artur da UnB.
    """
    a, b = tokens(marcado), tokens(docente)
    if not a or not b:
        return False
    if a == b:
        return True
    return len(a) >= 2 and a <= b


def nivel(docentes: list[str], marcados: dict[str, str]) -> tuple[str | None, str | None]:
    """Pior marcação entre os docentes da turma: ('vetar'|'evitar'|None, nome)."""
    pior, quem = None, None
    for d in docentes:
        for nome, niv in marcados.items():
            if niv not in ("vetar", "evitar") or not casa(nome, d):
                continue
            if niv == "vetar":
                return "vetar", d
            if pior is None:
                pior, quem = "evitar", d
    return pior, quem


def sugestoes(nome: str, conhecidos: list[str], n: int = 5) -> list[str]:
    """Docentes da oferta com nome parecido (para a GUI sugerir)."""
    alvo = normalizar(nome)
    if not alvo:
        return []
    exatos = [c for c in conhecidos if casa(nome, c)]
    if exatos:
        return exatos[:n]
    pares = [(difflib.SequenceMatcher(None, alvo, normalizar(c)).ratio(), c) for c in conhecidos]
    return [c for r, c in sorted(pares, reverse=True) if r >= 0.6][:n]
