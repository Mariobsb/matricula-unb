"""O que voce PODE cursar agora: obrigatorias e optativas do curriculo de
Mecatronica, filtradas por pre-requisito cumprido, oferta em 2026.2, vaga
livre e ausencia de choque com a grade atual.

    python disponiveis.py
    python disponiveis.py --tudo     # mostra tambem lotadas e com choque
    python disponiveis.py --periodo 2027.1
"""

from __future__ import annotations

import argparse
import re
import sys
import time

from turmas import _buscar_uma_vez, ler_periodo

# as listas abaixo são da SUA grade/interesses de 2026.2; para outro
# semestre use --periodo AAAA.N (e ajuste as listas)
PERIODO = (2026, 2)

from common import log

# ------------------------------------------------- sua grade de 2026.2
GRADE = {
    "ENM0121 T02 (Mecanica 2)": "24M12",       # Seg/Qua 08:00-09:50
    "CIC0229 T02 (Circ Logicos)": "24M34",     # Seg/Qua 10:00-11:50
    "ENE0068 T02 (SSTD)": "24T23",             # Seg/Qua 14:00-15:50
    "ENE0066 T05 (Intro Circ Elet)": "3M12",   # Ter 08:00-09:50
    "CIC0231 T04 (Lab Circ Logicos)": "6M12",  # Sex 08:00-09:50
}

APROVADAS = {
    "CIC0004", "MAT0025", "FTD0021", "IQD0126", "IQD0125", "MAT0026",
    "IFD0171", "IFD0173", "FTD0018", "MAT0031", "EST0023", "MAT0027",
    "ENM0190", "CIC0090", "IFD0175", "IFD0177", "IFD0179", "ENM0126",
    "ENE0082", "ENE0067", "MAT0053",
}
CURSANDO = {"ENM0121", "CIC0229", "ENE0068", "ENE0066", "CIC0231"}

# equivalencias: cursar A vale como B (confirmado na ficha do SIGAA)
EQUIV = {
    "IQD0125": {"IQD0058", "IQD0153", "IQD0245"},
    "ENM0120": {"ENM0203"}, "ENM0203": {"ENM0120"},
    "ENM0121": {"ENM0217"}, "ENM0217": {"ENM0121"},
    "CIC0229": {"CIC0228"}, "CIC0231": {"CIC0230"},
}
CUMPRIDAS = set(APROVADAS)
for _b, _e in EQUIV.items():
    if _b in APROVADAS:
        CUMPRIDAS |= _e

# curriculo de Mecatronica (do fluxograma) - codigo: [pre-requisitos]
CURRICULO = {
    "ENM0203": ["MAT0025", "MAT0031", "IFD0171"],
    "ENM0217": ["MAT0031", "IFD0171"],
    "ENE0068": ["ENE0067"],
    "ENE0304": ["ENE0067", "ENE0066"],
    "ENE0282": ["ENE0067", "ENE0066"],
    "ENM0164": ["ENM0203"],
    "CIC0231": ["CIC0004"],
    "CIC0229": ["CIC0004"],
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

# unidades que ofertam os componentes do curso
DEPTOS = {"443": "Eng. Eletrica", "449": "Eng. Mecanica",
          "508": "Ciencia da Computacao", "429": "Fac. Tecnologia",
          "760": "Eng. de Producao", "467": "Ecologia"}


def blocos(codigo: str) -> set:
    out = set()
    for p in (codigo or "").split():
        m = re.fullmatch(r"([2-7]+)([MTN])([1-6]+)", p.strip())
        if m:
            d, t, s = m.groups()
            out |= {(x, t, y) for x in d for y in s}
    return out


OCUPADO = {b for h in GRADE.values() for b in blocos(h)}


def choque(horario: str) -> str | None:
    b = blocos(horario)
    for nome, h in GRADE.items():
        if b & blocos(h):
            return nome.split(" (")[0]
    return None


def pode_cursar(cod: str) -> tuple[bool, list]:
    """Ja fez? Ja cursa? Cumpre os pre-requisitos?"""
    if cod in CUMPRIDAS or cod in APROVADAS:
        return False, ["ja aprovada"]
    if cod in CURSANDO:
        return False, ["ja cursando"]
    faltam = [p for p in CURRICULO.get(cod, []) if p not in CUMPRIDAS]
    return (not faltam), faltam


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tudo", action="store_true")
    ap.add_argument("--periodo", default="2026.2",
                    help="semestre das turmas, ex.: 2027.1 (padrão: 2026.2)")
    args = ap.parse_args()
    global PERIODO
    PERIODO = ler_periodo(args.periodo) or ap.error("período inválido (use AAAA.N)")

    print(f"SUA GRADE 2026.2 (turmas consultadas em {PERIODO[0]}.{PERIODO[1]}):")
    for k, v in GRADE.items():
        print(f"   {k:<34} {v}")
    print()

    log("lendo a oferta das unidades do curso...", "info")
    oferta: dict[str, list] = {}
    for dep, nome in DEPTOS.items():
        for t in range(4):
            try:
                L = _buscar_uma_vez(dep, "G", *PERIODO)
                if L:
                    for r in L:
                        oferta.setdefault(r["codigo"], []).append(r)
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(3)
        else:
            log(f"  {nome}: sem resposta", "aviso")

    prontas, bloqueadas = [], []
    for cod in sorted(CURRICULO):
        ok, motivo = pode_cursar(cod)
        (prontas if ok else bloqueadas).append((cod, motivo))

    print("=" * 106)
    print("OBRIGATORIAS QUE VOCE PODE CURSAR (pre-requisito cumprido)")
    print("=" * 106)
    achou = False
    for cod, _ in prontas:
        turmas = oferta.get(cod, [])
        # o codigo do curriculo pode ser ofertado sob o equivalente
        for eq in EQUIV.get(cod, ()):
            turmas = turmas or oferta.get(eq, [])
        if not turmas:
            print(f"\n{cod}  -- nao ofertada em {PERIODO[0]}.{PERIODO[1]}")
            continue
        print(f"\n{cod}")
        for r in sorted(turmas, key=lambda x: x["turma"]):
            liv = r["livres"] or 0
            c = choque(r["horario"])
            st = "LIVRE!" if (liv > 0 and not c) else ("choca " if liv > 0 else "lotada")
            if not args.tudo and st != "LIVRE!":
                continue
            achou = True
            print(f"   [{st}] {r['codigo']} T{r['turma']:<3} {liv:>3}v "
                  f"({r['ocupadas']}/{r['ofertadas']})  {r['disciplina'][:34]:<34} "
                  f"{r['horario'][:30]}" + (f"  <- {c}" if c else ""))
    if not achou and not args.tudo:
        print("\n  (use --tudo para ver as lotadas e as com choque)")

    print("\n" + "=" * 106)
    print("OBRIGATORIAS BLOQUEADAS (falta pre-requisito)")
    print("=" * 106)
    for cod, faltam in bloqueadas:
        if faltam and faltam[0] not in ("ja aprovada", "ja cursando"):
            print(f"   {cod:<9} falta: {', '.join(faltam)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
