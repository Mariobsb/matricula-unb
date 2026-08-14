"""Horarios SIGAA (codigos tipo 24M12): expansao, exibicao e choque.

Modulo CANONICO — substitui as copias de blocos()/choque() espalhadas em
plano.py, optativas.py, cacador.py e situacao.py.
"""

from __future__ import annotations

import re

DIAS = {"2": "Seg", "3": "Ter", "4": "Qua", "5": "Qui", "6": "Sex", "7": "Sáb"}
INICIO = {
    "M": {"1": "08:00", "2": "09:00", "3": "10:00", "4": "11:00", "5": "12:00"},
    "T": {"1": "13:00", "2": "14:00", "3": "15:00", "4": "16:00", "5": "17:00",
          "6": "18:00"},
    "N": {"1": "19:00", "2": "19:50", "3": "20:50", "4": "21:40"},
}
_PARTE = re.compile(r"([2-7]+)([MTN])([1-6]+)")


def blocos(codigo: str) -> set[tuple[str, str, str]]:
    """'24T45 6M12' -> {(dia, turno, slot), ...}. Ignora texto extra."""
    saida: set[tuple[str, str, str]] = set()
    for m in _PARTE.finditer(codigo or ""):
        dias, turno, slots = m.groups()
        saida |= {(d, turno, s) for d in dias for s in slots
                  if s in INICIO[turno]}
    return saida


def humano(codigo: str) -> str:
    """'24T45' -> 'Seg/Qua 16:00-17:50' (cada slot dura 50 min)."""
    partes = []
    for m in _PARTE.finditer(codigo or ""):
        dias, turno, slots = m.groups()
        ini = INICIO[turno].get(slots[0], "?")
        fim = INICIO[turno].get(slots[-1], "?")
        if fim != "?":
            h, mm = int(fim[:2]), int(fim[3:])
            tot = h * 60 + mm + 50
            fim = f"{tot // 60:02d}:{tot % 60:02d}"
        partes.append(f"{'/'.join(DIAS[d] for d in dias)} {ini}-{fim}")
    return "; ".join(partes) or (codigo or "")


def chocam(a: str, b: str) -> bool:
    return bool(blocos(a) & blocos(b))


def contra_grade(horario: str, grade: dict[str, str]) -> str | None:
    """Devolve o rotulo da primeira disciplina da grade que conflita, ou None."""
    b = blocos(horario)
    for rotulo, h in grade.items():
        if b & blocos(h):
            return rotulo
    return None


def proibido(horario: str, regras: list[dict]) -> str | None:
    """Regras tipo {'dias':'35','turno':'T','rotulo':'ter/qui a tarde'}."""
    b = blocos(horario)
    for r in regras or []:
        if any(d in r["dias"] and t == r["turno"] for d, t, _ in b):
            return r.get("rotulo", f"{r['dias']}{r['turno']}")
    return None
