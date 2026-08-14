"""Cruza os obrigatorios pendentes com as turmas que tem vaga e cabem na grade.

Aplica tres filtros: vaga livre, sem choque com o que ja esta garantido, e as
janelas que voce marcou como impossiveis.

    python candidatas.py
"""

from __future__ import annotations

import sys

from plano import GARANTIDAS, Turma, expandir, humano
from turmas import buscar

from common import log

# Unidades que ofertam os componentes da Mecatronica
DEPTOS = {
    "443": "Eng. Eletrica",
    "449": "Eng. Mecanica",
    "508": "Ciencia da Computacao",
    "429": "Faculdade de Tecnologia",
    "518": "Matematica",
    "524": "Instituto de Fisica",
    "467": "Ecologia",
    "437": "Eng. Civil e Ambiental",
}

# Grafo de pre-requisitos, do fluxograma do curso.
PREREQ = {
    "ENM0203": ["MAT0025", "MAT0031", "IFD0171"],
    "ENM0217": ["MAT0031", "IFD0171"],
    "ENE0068": ["ENE0067"],
    "ENE0304": ["ENE0067", "ENE0066"],
    "ENE0282": ["ENE0067", "ENE0066"],
    "ENM0164": ["ENM0203"],
    "CIC0231": ["CIC0004"],
    "ENE0045": ["IFD0179", "ENE0304", "ENE0282"],
    "ENE0046": ["IFD0179", "ENE0304", "ENE0282"],
    "ENE0047": ["IFD0179", "ENE0304", "ENE0282"],
    "ENM0127": ["ENM0164"],
    "ENM0128": ["MAT0027", "IFD0175", "IFD0177"],
    "CIC0099": ["CIC0229", "CIC0231"],
    "ENE0048": ["ENE0047"],
    "ENE0077": ["ENE0304", "ENE0282"],
    "ENM0027": ["ENM0127"],
    "ENM0084": ["ENM0128"],
    "FTD0019": ["FTD0018"],
    "CIC0124": ["CIC0090"],
    "CIC0256": [],
    "ENE0078": ["ENE0077"],
    "ENE0079": ["ENE0077"],
    "ENE0438": ["ENE0045"],
    "ENM0134": ["ENM0027"],
    "CIC0248": ["CIC0099"],
    "ECL0014": [],
    "ENE0167": ["ENE0068", "ENE0079"],
    "ENE0355": ["ENE0045"],
    "ENM0195": ["ENE0078", "CIC0124"],
    "ENM0289": ["ENE0077", "ENM0217", "ENM0164"],
    "FTD0020": ["FTD0019"],
    "FTD0022": [],
    "FTD0023": ["FTD0022"],
    "FTD0015": [],
}

# Aprovadas no historico. Cursando NAO conta: o pre-requisito exige aprovacao.
APROVADAS = {
    "CIC0004", "MAT0025", "FTD0021", "IQD0126", "IQD0125", "MAT0026",
    "IFD0171", "IFD0173", "FTD0018", "MAT0031", "EST0023", "MAT0027",
    "ENM0190", "CIC0090", "IFD0175", "IFD0177", "IFD0179", "ENM0126",
    "ENE0082", "ENE0067", "MAT0053",
}


def prereq_ok(codigo: str) -> tuple[bool, list[str]]:
    faltam = [p for p in PREREQ.get(codigo, []) if p not in APROVADAS]
    return (not faltam), faltam

# Obrigatorios da estrutura 6912/2 que ainda faltam (lidos do SIGAA)
PENDENTES = {
    "ENM0203": "ESTATICA APLICADA",
    "ENE0068": "SINAIS E SISTEMAS EM TEMPO DISCRETO (SSTD)",
    "ENE0282": "LABORATORIO DE CIRCUITOS ELETRICOS",
    "ENE0304": "CIRCUITOS ELETRICOS",
    "ENM0164": "MECANICA DOS MATERIAIS 1",
    "ENM0217": "DINAMICA APLICADA",
    "CIC0231": "LABORATORIO DE CIRCUITOS LOGICOS",
    "ENE0045": "ELETRONICA",
    "ENE0046": "LABORATORIO DE ELETRONICA",
    "ENE0047": "CONVERSAO ELETROMECANICA DE ENERGIA",
    "ENM0127": "TECNOLOGIA DE FABRICACAO 1",
    "ENM0128": "TRANSPORTE DE CALOR E MASSA",
    "CIC0099": "ORGANIZACAO E ARQUITETURA DE COMPUTADORES",
    "ENE0048": "LAB. DE CONVERSAO ELETROMECANICA",
    "ENE0077": "CONTROLE DE SISTEMAS DINAMICOS",
    "ENM0027": "TECNOLOGIAS DE COMANDO NUMERICO",
    "ENM0084": "SISTEMAS HIDRAULICOS E PNEUMATICOS",
    "FTD0019": "ATIVIDADE DE EXTENSAO 1",
    "CIC0124": "REDES DE COMPUTADORES",
    "CIC0256": "PRATICA EXTENSIONISTA EM COMPUTACAO A",
    "ENE0078": "LAB. DE CONTROLE DE SISTEMAS DINAMICOS",
    "ENE0079": "CONTROLE NO ESPACO DE ESTADOS",
    "ENE0438": "PROJETO INTEGRADOR DE TECNOLOGIAS",
    "ENM0134": "SISTEMAS INTEGRADOS DE MANUFATURA",
    "CIC0248": "SISTEMAS DE TEMPO REAL",
    "ECL0014": "CIENCIAS DO AMBIENTE",
    "ENE0167": "CONTROLE DIGITAL",
    "ENE0355": "INSTRUMENTACAO ELETRONICA E SENSORES",
    "ENM0195": "MODELAGEM E IMPL. DE SISTEMAS A EVENTOS DISC.",
    "ENM0289": "PROJETO DE MAQUINAS CONTROLADAS POR COMPUTADOR",
    "FTD0020": "ATIVIDADE DE EXTENSAO 2",
    "FTD0022": "PROJETO FINAL DE CURSO 1",
    "FTD0023": "PROJETO FINAL DE CURSO 2",
    "FTD0015": "ESTAGIO CURRICULAR",
}

# Janelas impossiveis para voce: terca e quinta a tarde
BLOQUEADOS: set[tuple[str, str, str]] = set()
for _dia in ("3", "5"):
    for _slot in ("1", "2", "3", "4", "5", "6"):
        BLOQUEADOS.add((_dia, "T", _slot))


def bloqueada(t: Turma) -> bool:
    return bool(t.blocos & BLOQUEADOS)


def main() -> int:
    todas: list[Turma] = []
    for dep, nome in DEPTOS.items():
        log(f"buscando {nome} (depto {dep})...", "info")
        for r in buscar(dep):
            if r["codigo"] in PENDENTES and (r["livres"] or 0) > 0:
                todas.append(Turma(r["codigo"], r["turma"],
                                   PENDENTES[r["codigo"]], r["horario"],
                                   r["livres"]))

    print()
    print("=" * 92)
    print("GRADE JA GARANTIDA")
    for g in GARANTIDAS:
        print(f"  {g.id:<13} {humano(g.horario)}")
    print("=" * 92)

    viaveis, descartadas = [], []
    for t in sorted(todas, key=lambda x: (-x.vagas, x.codigo)):
        ok, faltam = prereq_ok(t.codigo)
        if not ok:
            descartadas.append((t, f"falta pre-req: {','.join(faltam)}"))
        elif bloqueada(t):
            descartadas.append((t, "terca/quinta a tarde"))
        elif any(t.conflita(g) for g in GARANTIDAS):
            quem = ", ".join(g.codigo for g in GARANTIDAS if t.conflita(g))
            descartadas.append((t, f"choca com {quem}"))
        else:
            viaveis.append(t)

    print(f"\n### VIAVEIS ({len(viaveis)}) - pre-requisito cumprido, tem vaga, "
          f"cabem na grade, fora de ter/qui a tarde\n")
    print(f"  {'TURMA':<14} {'VAGAS':>5}  {'HORARIO':<26} DISCIPLINA")
    print("  " + "-" * 88)
    for t in viaveis:
        print(f"  {t.id:<14} {t.vagas:>5}  {humano(t.horario):<26} {t.nome[:34]}")

    print(f"\n### DESCARTADAS ({len(descartadas)})\n")
    for t, motivo in descartadas:
        print(f"  {t.id:<14} {t.vagas:>5}  {humano(t.horario):<26} "
              f"{t.nome[:26]:<26} <- {motivo}")

    # quais viaveis podem coexistir entre si
    print("\n### CHOQUES ENTRE AS VIAVEIS (nao da para pegar as duas)\n")
    houve = False
    for i, a in enumerate(viaveis):
        for b in viaveis[i + 1:]:
            if a.codigo != b.codigo and a.conflita(b):
                print(f"  {a.id} x {b.id}")
                houve = True
    if not houve:
        print("  nenhum - todas as viaveis podem ser combinadas livremente")
    return 0


if __name__ == "__main__":
    sys.exit(main())
