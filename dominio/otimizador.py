"""Otimizador de grade: escolhe a melhor combinacao de turmas sem conflito.

Backtracking com poda (branch-and-bound). O dominio real e de dezenas de turmas,
entao busca exata cabe folgado. Cada 'desejo' e uma disciplina com uma ou mais
turmas candidatas; a solucao escolhe no maximo uma turma por disciplina, sem
choque entre si nem com a grade ja fixa, respeitando horarios proibidos, e
maximiza o valor (prioridade + preferencia por menos buracos e mais vagas).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import horarios


@dataclass
class TurmaCand:
    codigo: str
    turma: str
    horario: str
    vagas: int = 0
    docente: str = ""
    blocos: frozenset = field(default_factory=frozenset)

    def __post_init__(self):
        self.blocos = frozenset(horarios.blocos(self.horario))


@dataclass
class Desejo:
    codigo: str
    prioridade: int = 1           # peso; maior = mais importante
    turmas: list[TurmaCand] = field(default_factory=list)
    obrigatoria: bool = False     # se True, solucao sem ela e descartada


def _valor(sel: list[TurmaCand], desejos: dict[str, Desejo]) -> float:
    v = 0.0
    ocupados: set = set()
    for t in sel:
        v += 100 * desejos[t.codigo].prioridade      # prioridade domina
        v += min(t.vagas, 30) * 0.3                  # desempata por folga
        ocupados |= t.blocos
    # penaliza dias com aula (menos deslocamentos) — leve
    dias = {b[0] for b in ocupados}
    v -= len(dias) * 0.5
    return v


def resolver(desejos: list[Desejo], grade_fixa: dict[str, str],
             proibidos: list[dict], max_disciplinas: int | None = None) -> dict:
    """Devolve a melhor selecao viavel. grade_fixa = {rotulo: horario} intocavel."""
    fixos = frozenset(b for h in grade_fixa.values() for b in horarios.blocos(h))
    dmap = {d.codigo: d for d in desejos}
    ordem = sorted(desejos, key=lambda d: -d.prioridade)

    melhor = {"valor": float("-inf"), "sel": []}
    obrig = {d.codigo for d in desejos if d.obrigatoria}

    def cabe(t: TurmaCand, usados: set) -> str | None:
        if t.vagas <= 0:
            return "sem vaga"
        if t.blocos & fixos:
            return "choca com a grade fixa"
        if t.blocos & usados:
            return "choca com outra escolhida"
        p = horarios.proibido(t.horario, proibidos)
        if p:
            return f"horário proibido ({p})"
        return None

    def limite_otimista(i: int, atual: float) -> float:
        # limite SUPERIOR admissivel: melhor valor possivel das restantes,
        # incluindo o bonus de vagas (senao subestima e a poda fica invalida,
        # descartando a solucao otima). Ignora a penalidade de dias (so reduz).
        extra = 0.0
        for j in range(i, len(ordem)):
            d = ordem[j]
            melhor_v = max((min(t.vagas, 30) for t in d.turmas
                            if t.vagas > 0), default=0)
            extra += 100 * d.prioridade + melhor_v * 0.3
        return atual + extra

    def bt(i: int, sel: list[TurmaCand], usados: set):
        nonlocal melhor
        if limite_otimista(i, _valor(sel, dmap)) <= melhor["valor"]:
            return  # poda
        if i == len(ordem):
            escolhidos = {t.codigo for t in sel}
            if obrig - escolhidos:
                return
            if max_disciplinas and len(sel) > max_disciplinas:
                return
            v = _valor(sel, dmap)
            if v > melhor["valor"]:
                melhor = {"valor": v, "sel": list(sel)}
            return
        d = ordem[i]
        # opcao: pegar alguma turma dela
        for t in sorted(d.turmas, key=lambda x: -x.vagas):
            if cabe(t, usados) is None:
                if max_disciplinas and len(sel) + 1 > max_disciplinas:
                    continue
                bt(i + 1, sel + [t], usados | t.blocos)
        # opcao: pular a disciplina (se nao obrigatoria)
        if not d.obrigatoria:
            bt(i + 1, sel, usados)

    bt(0, [], set())

    sel = melhor["sel"]
    fora = [d.codigo for d in desejos if d.codigo not in {t.codigo for t in sel}]
    return {
        "escolhidas": [{"codigo": t.codigo, "turma": t.turma,
                        "horario": t.horario, "humano": horarios.humano(t.horario),
                        "vagas": t.vagas, "docente": t.docente} for t in sel],
        "fora": fora,
        "valor": melhor["valor"] if sel else 0,
        "motivo_fora": {c: _por_que_fora(dmap[c], grade_fixa, sel, proibidos, fixos)
                        for c in fora},
    }


def _por_que_fora(d: Desejo, grade_fixa, sel, proibidos, fixos) -> str:
    usados = frozenset(b for t in sel for b in t.blocos)
    razoes = []
    for t in d.turmas:
        if t.vagas <= 0:
            razoes.append(f"T{t.turma}: sem vaga")
        elif t.blocos & fixos:
            razoes.append(f"T{t.turma}: choca com a grade fixa")
        elif t.blocos & usados:
            razoes.append(f"T{t.turma}: choca com outra do plano")
        elif horarios.proibido(t.horario, proibidos):
            razoes.append(f"T{t.turma}: horário proibido")
    return "; ".join(razoes) or "nenhuma turma viável"
