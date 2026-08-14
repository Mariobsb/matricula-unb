"""Monta combinacoes de grade sem conflito de horario.

Le os codigos de horario da UnB (ex.: `24T45` = seg+qua, turno tarde, slots 4-5),
expande em blocos de tempo e testa cada combinacao candidata contra a grade que
ja esta garantida.

    python plano.py
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

DIAS = {"2": "Seg", "3": "Ter", "4": "Qua", "5": "Qui", "6": "Sex", "7": "Sab"}

# Inicio de cada slot, em minutos desde a meia-noite. Cada slot dura ~55min,
# mas o que importa aqui e a sobreposicao, entao 1 slot = 1 unidade indivisivel.
SLOTS = {
    "M": {"1": "08:00", "2": "09:00", "3": "10:00", "4": "11:00", "5": "12:00"},
    "T": {"1": "13:00", "2": "14:00", "3": "15:00", "4": "16:00", "5": "17:00",
          "6": "18:00"},
    "N": {"1": "19:00", "2": "19:50", "3": "20:50", "4": "21:40"},
}


def expandir(codigo: str) -> set[tuple[str, str, str]]:
    """`24T45 6M12` -> {(dia, turno, slot), ...}"""
    blocos: set[tuple[str, str, str]] = set()
    for parte in codigo.split():
        m = re.fullmatch(r"([2-7]+)([MTN])([1-6]+)", parte.strip())
        if not m:
            continue
        dias, turno, slots = m.groups()
        for d in dias:
            for s in slots:
                if s in SLOTS[turno]:
                    blocos.add((d, turno, s))
    return blocos


def humano(codigo: str) -> str:
    partes = []
    for parte in codigo.split():
        m = re.fullmatch(r"([2-7]+)([MTN])([1-6]+)", parte.strip())
        if not m:
            continue
        dias, turno, slots = m.groups()
        ini = SLOTS[turno].get(slots[0], "?")
        fim_slot = SLOTS[turno].get(slots[-1], "?")
        if fim_slot == "?":
            fim = "?"
        else:  # cada slot dura 50 minutos
            h, mm = int(fim_slot[:2]), int(fim_slot[3:])
            total = h * 60 + mm + 50
            fim = f"{total // 60:02d}:{total % 60:02d}"
        partes.append(f"{'/'.join(DIAS[d] for d in dias)} {ini}-{fim}")
    return "; ".join(partes) or codigo


@dataclass
class Turma:
    codigo: str
    turma: str
    nome: str
    horario: str
    vagas: int
    blocos: set = field(default_factory=set)

    def __post_init__(self):
        self.blocos = expandir(self.horario)

    @property
    def id(self) -> str:
        return f"{self.codigo} T{self.turma}"

    def conflita(self, outra: "Turma") -> bool:
        return bool(self.blocos & outra.blocos)


# ------------------------------------------------------ dados de 07/08/2026

# Ja garantidas (matricula deferida nas etapas anteriores)
GARANTIDAS = [
    Turma("CIC0229", "01", "CIRCUITOS LOGICOS", "24T45", 4),
    Turma("ENE0066", "05", "INTRO CIRCUITOS ELETRICOS", "3M12", 0),
]

# Alvos escolhidos, na ordem em que o bot vai tentar (ver config.json)
CANDIDATAS = [
    Turma("ENM0120", "02", "MECANICA 1 (= ESTATICA APLICADA)", "46T23", 6),
    Turma("CIC0231", "04", "LAB CIRCUITOS LOGICOS", "6M12", 22),
    Turma("ENM0128", "02", "TRANSPORTE DE CALOR E MASSA", "35N12", 22),
    # rede de seguranca: mesmo slot da ENM0120, so entram se ela falhar
    Turma("ENE0068", "02", "SSTD (so se ENM0120 falhar)", "24T23", 5),
    Turma("CIC0124", "01", "REDES (so se ENM0120 falhar)", "24T23", 23),
]

# Trocar de turma e IMPOSSIVEL na extraordinaria (so da para adicionar),
# entao a grade ja garantida e imutavel nesta etapa.
TROCAS: dict[str, list[Turma]] = {}


def grade(turmas: list[Turma]) -> str:
    """Desenha a semana ocupada, para conferencia visual."""
    ocupado: dict[str, list[str]] = {d: [] for d in DIAS}
    for t in turmas:
        for d, turno, s in sorted(t.blocos):
            ocupado[d].append(f"{SLOTS[turno][s]} {t.codigo}")
    linhas = []
    for d, nome in DIAS.items():
        if ocupado[d]:
            linhas.append(f"    {nome}: " + ", ".join(sorted(set(ocupado[d]))))
    return "\n".join(linhas) or "    (vazio)"


def checar(turmas: list[Turma]) -> list[tuple[str, str]]:
    return [(a.id, b.id) for a, b in itertools.combinations(turmas, 2)
            if a.conflita(b)]


def main() -> None:
    print("=" * 78)
    print("GRADE ATUAL (ja garantida)")
    print("=" * 78)
    for t in GARANTIDAS:
        print(f"  {t.id:<14} {t.nome:<38} {humano(t.horario)}")
    print(grade(GARANTIDAS))

    print()
    print("=" * 78)
    print("CANDIDATAS x GRADE ATUAL")
    print("=" * 78)
    livres = []
    for c in CANDIDATAS:
        confs = [g.id for g in GARANTIDAS if c.conflita(g)]
        marca = "CONFLITA" if confs else "ok      "
        print(f"  [{marca}] {c.id:<14} {c.vagas:>3} vagas  {humano(c.horario):<28}"
              + (f" <- bate com {', '.join(confs)}" if confs else ""))
        if not confs:
            livres.append(c)

    print()
    print("=" * 78)
    print("COMBINACOES SEM NENHUM CONFLITO (mantendo a grade atual)")
    print("=" * 78)
    vistas = set()
    achadas = []
    for n in (3, 2, 1):
        for combo in itertools.combinations(livres, n):
            # nao faz sentido pegar duas turmas da mesma disciplina
            if len({c.codigo for c in combo}) != len(combo):
                continue
            if checar(list(GARANTIDAS) + list(combo)):
                continue
            chave = frozenset(c.id for c in combo)
            if chave in vistas:
                continue
            vistas.add(chave)
            achadas.append(combo)

    achadas.sort(key=lambda c: (-len(c), -min(x.vagas for x in c)))
    for i, combo in enumerate(achadas[:12], 1):
        risco = min(c.vagas for c in combo)
        print(f"\n  OPCAO {i}  ({len(combo)} disciplina(s) novas, "
              f"turma mais apertada tem {risco} vagas)")
        for c in combo:
            print(f"     + {c.id:<14} {c.nome:<38} {humano(c.horario)}")
        print("     Semana resultante:")
        print(grade(list(GARANTIDAS) + list(combo)))

    print()
    print("=" * 78)
    print("SE TROCAR ALGUMA TURMA QUE VOCE JA TEM")
    print("=" * 78)
    for cod, alternativas in TROCAS.items():
        atual = next(g for g in GARANTIDAS if g.codigo == cod)
        for alt in alternativas:
            base = [g for g in GARANTIDAS if g.codigo != cod] + [alt]
            confs = checar(base)
            status = "CONFLITA" if confs else "ok"
            print(f"\n  {cod}: T{atual.turma} ({humano(atual.horario)}) "
                  f"-> T{alt.turma} ({humano(alt.horario)}, {alt.vagas} vagas) "
                  f"[{status}]")
            if confs:
                print(f"     conflito: {confs}")
                continue
            compat = [c for c in CANDIDATAS
                      if not any(c.conflita(b) for b in base)]
            nomes = sorted({f"{c.codigo} T{c.turma}" for c in compat})
            print(f"     libera para: {', '.join(nomes) if nomes else '(nada novo)'}")

    print()
    print("ATENCAO: trocar de turma exige SAIR da atual antes de entrar na nova.")
    print("Na extraordinaria isso e arriscado: se voce sair e nao conseguir a")
    print("outra, fica sem a disciplina. So faca se a nova tiver vaga folgada.")


if __name__ == "__main__":
    main()
