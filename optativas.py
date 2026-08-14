"""Caca optativas por tema, com vaga livre e horario compativel.

Unidades conferidas contra a lista real do SIGAA (deptos.json), nao chutadas.
Filtra o que voce nao pode cursar: terca/quinta a tarde e choque com a grade
que voce ja fechou em 2026.2.

    python optativas.py
    python optativas.py --tema cerveja
    python optativas.py --tema producao --tudo    # lista a unidade inteira
"""

from __future__ import annotations

import argparse
import re
import sys

from turmas import buscar

from common import log

# --- sua grade fechada de 2026.2, para detectar choque -------------------
GRADE = {
    "ENM0121 T02": "24M12",     # Seg/Qua 08:00-09:50
    "CIC0229 T02": "24M34",     # Seg/Qua 10:00-11:50 (trocou da T01 em 12/08)
    "ENE0068 T02": "24T23",     # Seg/Qua 14:00-15:50
    "ENE0066 T05": "3M12",      # Ter 08:00-09:50
    "CIC0231 T04": "6M12",      # Sex 08:00-09:50
    # ENM0128 foi retirada pelo proprio Mario em 12/08
}


def blocos(codigo: str) -> set[tuple[str, str, str]]:
    saida = set()
    for parte in (codigo or "").split():
        m = re.fullmatch(r"([2-7]+)([MTN])([1-6]+)", parte.strip())
        if m:
            dias, turno, slots = m.groups()
            saida |= {(d, turno, s) for d in dias for s in slots}
    return saida


OCUPADO = {b for h in GRADE.values() for b in blocos(h)}


def choque(horario: str) -> str | None:
    b = blocos(horario)
    if b & OCUPADO:
        for nome, h in GRADE.items():
            if b & blocos(h):
                return nome
    if any(d in "35" and turno == "T" for d, turno, _ in b):
        return "ter/qui a tarde"
    return None


# --- temas: unidades REAIS (ver deptos.json) + palavras que interessam ----
TEMAS = {
    "escultura": (
        {"498": "Artes Visuais", "485": "Instituto de Artes",
         "492": "Artes Cenicas", "660": "Design"},
        ["ESCULTURA", "MODELAGEM", "CERAMICA", "CERÂMICA", "ATELIE", "ATELIÊ",
         "TRIDIMENSION", "FUNDICAO", "FUNDIÇÃO", "GRAVURA", "PINTURA",
         "DESENHO", "OFICINA", "VOLUME", "MATERIAIS EXPRESS", "ESCULT"],
    ),
    "biologia": (
        {"455": "Inst. Ciencias Biologicas", "464": "Biologia Celular",
         "466": "Ciencias Fisiologicas", "467": "Ecologia", "472": "Zoologia",
         "469": "Fitopatologia", "433": "Engenharia Florestal"},
        ["BIOLOGIA", "ECOLOGIA", "ZOOLOGIA", "BOTANICA", "BOTÂNICA",
         "GENETICA", "GENÉTICA", "EVOLUCAO", "EVOLUÇÃO", "MICROBIOLOGIA",
         "BIOTECNOLOGIA", "CERRADO", "FISIOLOGIA", "FAUNA", "FLORA",
         "ANIMAL", "VEGETAL", "BIODIVERS"],
    ),
    "cerveja": (
        {"760": "Eng. de Producao", "363": "Agronomia e Med. Veterinaria",
         "424": "Nutricao", "610": "Instituto de Quimica"},
        ["CERVEJ", "FERMENTA", "BEBIDA", "MALTE", "LEVEDURA", "DESTIL",
         "ALIMENTO", "AGROINDUSTR", "BIOPROCESS", "ENOLOG", "MICROBIOLOGIA"],
    ),
    "producao": (
        {"760": "Eng. de Producao"},
        [],  # vazio = lista a unidade inteira
    ),
    "empreendedorismo": (
        {"327": "Administracao", "323": "FACE", "1201": "Grad. Administracao",
         "548": "Economia", "429": "Faculdade de Tecnologia", "673": "FGA Gama"},
        ["EMPREEND", "INOVAC", "INOVAÇ", "STARTUP", "PLANO DE NEGOCIO",
         "NEGOCIOS", "NEGÓCIOS", "PROPRIEDADE INTELECTUAL", "INCUBA",
         "CRIATIV", "MARKETING", "MODELAGEM DE NEGOC"],
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tema", choices=list(TEMAS))
    ap.add_argument("--tudo", action="store_true",
                    help="mostra tambem lotadas e com choque de horario")
    args = ap.parse_args()

    temas = {args.tema: TEMAS[args.tema]} if args.tema else TEMAS
    print(f"Sua grade fechada: {', '.join(GRADE)}\n")

    for tema, (unidades, palavras) in temas.items():
        print("=" * 104)
        print(f"### {tema.upper()}")
        print("=" * 104)
        achados, falhas = [], []
        for dep, nome in unidades.items():
            log(f"  lendo {nome}...", "info")
            try:
                turmas = buscar(dep, tentativas=4)
                if not turmas:
                    falhas.append(nome)
                    continue
            except Exception as e:  # noqa: BLE001
                falhas.append(f"{nome} ({type(e).__name__})")
                continue
            for t in turmas:
                alvo = f"{t['codigo']} {t['disciplina']}".upper()
                if palavras and not any(p in alvo for p in palavras):
                    continue
                t["unidade"] = nome
                achados.append(t)

        if falhas:
            print(f"  (sem resposta do SIGAA em: {', '.join(falhas)})")
        if not achados:
            print("  nada encontrado\n")
            continue

        vistos, mostrados = set(), 0
        for t in sorted(achados, key=lambda x: (-(x["livres"] or -99), x["codigo"])):
            chave = (t["codigo"], t["turma"])
            if chave in vistos:
                continue
            vistos.add(chave)
            livres = t["livres"] or 0
            c = choque(t["horario"])
            if not args.tudo and (livres <= 0 or c):
                continue
            marca = f"!! {c[:18]:<18}" if c else "   " + " " * 18
            print(f"{marca} {t['codigo']:<9} T{t['turma']:<3} {livres:>3} vagas  "
                  f"{t['disciplina'][:40]:<40} {t['horario'][:30]}")
            mostrados += 1
        if not mostrados:
            print("  nenhuma com vaga E horario livre "
                  "(use --tudo para ver as descartadas)")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
