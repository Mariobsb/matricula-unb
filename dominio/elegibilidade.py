"""Elegibilidade: junta historico, equivalencias, pre/co-requisitos e horario.

Fonte unica de dados do aluno: dados/dados_aluno.json.
Curriculo local: dados/curriculo_mecatronica.json (extraido do fluxograma).
"""

from __future__ import annotations

import json
from pathlib import Path

from . import expressoes, horarios

RAIZ = Path(__file__).resolve().parent.parent
_ARQ_ALUNO = RAIZ / "dados" / "dados_aluno.json"
_ARQ_CURRICULO = RAIZ / "dados" / "curriculo_mecatronica.json"


class Aluno:
    def __init__(self, caminho: Path | None = None):
        d = json.loads((caminho or _ARQ_ALUNO).read_text(encoding="utf-8"))
        self.dados = d
        self.aprovadas: set[str] = set(d["aprovadas"])
        self.cursando: dict = d["cursando"]
        self.equivalencias: dict = {k: v for k, v in d["equivalencias"].items()
                                    if not k.startswith("_")}
        self.corequisitos: dict = {k: v for k, v in d["corequisitos"].items()
                                   if not k.startswith("_")}
        self.horarios_proibidos: list = d.get("horarios_proibidos", [])
        self.interesses: list = d.get("interesses", [])

    # -------------------------------------------------------- historico
    @property
    def cumpridas(self) -> set[str]:
        """Aprovadas + o que elas valem por equivalencia."""
        out = set(self.aprovadas)
        for base, eqs in self.equivalencias.items():
            if base in self.aprovadas:
                out |= set(eqs)
        return out

    @property
    def grade(self) -> dict[str, str]:
        """{'CIC0229 T02': '24M34', ...} das disciplinas em curso."""
        return {f"{cod} T{info['turma']}": info["horario"]
                for cod, info in self.cursando.items()}

    def status(self, codigo: str) -> str | None:
        cod = codigo.upper()
        if cod in self.aprovadas or cod in self.cumpridas:
            # cumpridas inclui equivalencias de aprovadas
            if cod in self.aprovadas:
                return "aprovada"
            return "aprovada (equivalencia)"
        # cursando, direto ou por equivalencia
        em_curso = set(self.cursando)
        for base, eqs in self.equivalencias.items():
            if base in em_curso and cod in eqs:
                return "cursando (equivalencia)"
        if cod in em_curso:
            return "cursando"
        return None

    # ------------------------------------------------------ verificacoes
    def pre_requisito(self, expressao: str) -> dict:
        """Resolve a expressao E/OU da ficha contra o que ele ja cumpriu."""
        return expressoes.analisar(expressao or "", self.cumpridas)

    def componente_equivalente(self, codigo: str) -> set[str]:
        """Fecho da equivalencia tratada como NAO direcionada. Os dados do SIGAA
        nem sempre sao simetricos (IQD0125->IQD0058 sem volta), entao aqui
        garantimos que todo o grupo equivalente compartilhe a mesma identidade."""
        cod = codigo.upper()
        vis, fila = {cod}, [cod]
        while fila:
            c = fila.pop()
            viz = set(self.equivalencias.get(c, []))
            for k, vs in self.equivalencias.items():   # arestas reversas
                if c in vs:
                    viz.add(k)
            for n in viz:
                if n not in vis:
                    vis.add(n)
                    fila.append(n)
        return vis

    def corequisitos_de(self, codigo: str) -> list[str]:
        return list(self.corequisitos.get(codigo.upper(), []))

    def corequisitos_afetados(self, codigo: str) -> list[str]:
        """BIDIRECIONAL: correquisitos que `codigo` exige + disciplinas que
        exigem `codigo` como correquisito (essas cairiam junto na retirada)."""
        cod = codigo.upper()
        out = set(self.corequisitos.get(cod, []))
        for k, vs in self.corequisitos.items():
            if cod in vs:
                out.add(k)
        return sorted(out)

    def corequisito_satisfeito(self, codigo: str) -> tuple[bool, list[str]]:
        """Correquisito vale se aprovado OU cursando (o SIGAA aceita ambos)."""
        pendentes = [c for c in self.corequisitos_de(codigo)
                     if self.status(c) is None]
        return (not pendentes), pendentes

    def checar_horario(self, horario: str, ignorar: set[str] | None = None,
                       outro_semestre: bool = False) -> str | None:
        """None se cabe; senao o motivo. `ignorar` tira certas disciplinas da
        grade (usado na troca: a que vai ser largada nao conta como choque).
        `outro_semestre`: turma de um semestre que NAO e o que voce cursa agora
        (ex.: 2027.1 em dezembro) -> a grade atual nao vale; so os horarios
        proibidos."""
        grade = {} if outro_semestre else {
            k: v for k, v in self.grade.items()
            if not (ignorar and k.split(" T")[0] in ignorar)}
        c = horarios.contra_grade(horario, grade)
        if c:
            return f"choca com {c}"
        p = horarios.proibido(horario, self.horarios_proibidos)
        if p:
            return f"horário proibido ({p})"
        return None

    def avaliar_alvo(self, codigo: str, horario: str | None = None,
                     expressao_pre: str | None = None,
                     ignorar: set[str] | None = None,
                     outro_semestre: bool = False) -> dict:
        """Veredito completo para criar (ou recusar) uma tarefa de matricula.
        `ignorar`: disciplinas a desconsiderar em choque e status (troca)."""
        cod = codigo.upper()
        problemas: list[str] = []
        st = self.status(cod)
        if st and not (ignorar and cod in ignorar):
            problemas.append(f"já {st}")
        if expressao_pre is not None:
            pre = self.pre_requisito(expressao_pre)
            if not pre["ok"]:
                problemas.append("falta pré-requisito: " + ", ".join(pre["faltam"]))
        ok_co, pend = self.corequisito_satisfeito(cod)
        if not ok_co:
            problemas.append("correquisito pendente: " + ", ".join(pend))
        if horario:
            h = self.checar_horario(horario, ignorar=ignorar,
                                    outro_semestre=outro_semestre)
            if h:
                problemas.append(h)
        return {"ok": not problemas, "problemas": problemas, "status": st}


def carregar_curriculo() -> list[dict]:
    return json.loads(_ARQ_CURRICULO.read_text(encoding="utf-8"))
