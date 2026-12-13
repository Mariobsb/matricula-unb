"""Panorama unico: vagas de tudo que interessa, com choque e pre-requisito.

    python situacao.py
    python situacao.py --periodo 2027.1
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from optativas import choque
from turmas import _buscar_uma_vez, ler_periodo

# as listas abaixo são da SUA grade/interesses de 2026.2; para outro
# semestre use --periodo AAAA.N (e ajuste as listas)
PERIODO = (2026, 2)

from common import log

# codigo -> (depto, rotulo, turmas de interesse ou [] para todas)
INTERESSE = [
    ("ENM0120", "449", "MECANICA 1 (= Estatica) - pedido ao coordenador", []),
    ("ENM0203", "449", "ESTATICA APLICADA (mesmo que ENM0120)", []),
    ("ENM0121", "449", "MECANICA 2 (= Dinamica Aplicada) - LIVRE p/ pegar", []),
    ("ENM0164", "449", "MECANICA DOS MATERIAIS 1 (depende de Estatica)", []),
    ("CIC0229", "508", "CIRCUITOS LOGICOS - troca T01->T02 pedida", []),
    ("CIC0231", "508", "LAB CIRCUITOS LOGICOS - voce ja tem a T04", []),
    ("ENE0068", "443", "SSTD - voce ja tem a T02", []),
    ("ENM0128", "449", "TRANSPORTE DE CALOR - voce ja tem a T02", []),
    ("IQD0004", "610", "FUNDAMENTOS DE PRODUCAO DE CERVEJA", []),
    ("CDT1105", "643", "FUND. EMPREENDEDORISMO JUNIOR", []),
    ("CEL0091", "464", "INTRODUCAO A BIOTECNOLOGIA", []),
    ("GEM0006", "471", "BIOLOGIA GERAL E EVOLUCAO", []),
    ("EPR0064", "760", "ENGENHARIA ECONOMICA", []),
    ("VIS0233", "498", "SEMINARIO TEORIA/CRITICA/HIST. DA ARTE", []),
]

JA_MATRICULADO = {"CIC0229 T01", "ENE0068 T02", "ENM0128 T02",
                  "CIC0231 T04", "ENE0066 T05", "ENM0121 T02"}

# Pre-requisitos conferidos na ficha publica do SIGAA (prereq.py / ficha).
# Sem isto o panorama marca como "livre" disciplina que voce nao pode cursar -
# foi o que aconteceu com a ENM0164 em 11/08.
PREREQ_OK = {
    "ENM0120": True,    # IFD0171 E MAT0026 E MAT0031 - todas aprovadas
    "ENM0203": True,    # IFD0171 E MAT0031 E MAT0025 - todas aprovadas
    "ENM0121": True,    # IFD0171 E MAT0027 E MAT0031 - todas aprovadas
    "ENM0164": False,   # ENM0163 OU ENM0120 OU ENM0203 - nenhuma aprovada
    "CIC0229": True,    # CIC0004 aprovada
    "CIC0231": True,    # CIC0004 aprovada
    "ENE0068": True,    # ENE0067 aprovada
    "ENM0128": True,    # MAT0027 E IFD0175 E IFD0177 - aprovadas
    "IQD0004": True,    # IQD0058 OU CEL0054; IQD0125 equivale a IQD0058
    "CDT1105": True,    # sem pre-requisito
    "CEL0091": True,    # sem pre-requisito
    "GEM0006": True,    # sem pre-requisito
    "EPR0064": True,    # EST0023 aprovada
    "VIS0233": True,    # sem pre-requisito
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--periodo", default="2026.2",
                    help="semestre das turmas, ex.: 2027.1 (padrão: 2026.2)")
    args = ap.parse_args()
    global PERIODO
    PERIODO = ler_periodo(args.periodo) or ap.error("período inválido (use AAAA.N)")
    print(f"PANORAMA {PERIODO[0]}.{PERIODO[1]} - {datetime.now():%d/%m %H:%M:%S}")
    print("=" * 108)

    por_depto: dict[str, list] = {}
    for cod, dep, rotulo, turmas in INTERESSE:
        por_depto.setdefault(dep, []).append((cod, rotulo))

    cache: dict[str, list] = {}
    for dep in por_depto:
        for t in range(1, 5):
            try:
                L = _buscar_uma_vez(dep, "G", *PERIODO)
                if L:
                    cache[dep] = L
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(3)
        else:
            log(f"  unidade {dep}: sem resposta", "aviso")

    novidades = []
    for cod, dep, rotulo, _ in INTERESSE:
        linhas = [r for r in cache.get(dep, []) if r["codigo"] == cod]
        print(f"\n{cod}  {rotulo}")
        if not linhas:
            print("   (nao ofertada ou unidade sem resposta)")
            continue
        for r in sorted(linhas, key=lambda x: x["turma"]):
            rot = f"{cod} T{r['turma'].strip()}"
            liv = r["livres"] or 0
            c = choque(r["horario"])
            sem_prereq = PREREQ_OK.get(cod) is False
            if rot in JA_MATRICULADO:
                marca = "SUA   "
            elif sem_prereq:
                marca = "PREREQ"
            elif liv > 0 and not c:
                marca = "LIVRE!"
                novidades.append(f"{rot} ({liv} vaga(s))")
            elif liv > 0:
                marca = "choca "
            else:
                marca = "lotada"
            print(f"   [{marca}] T{r['turma'].strip():<3} {liv:>3}v "
                  f"({r['ocupadas']}/{r['ofertadas']})  "
                  f"{r['docente'][:30]:<30} {r['horario'][:28]}"
                  + (f"  <- {c}" if c and liv > 0 else ""))

    print("\n" + "=" * 108)
    if novidades:
        print("COM VAGA E SEM CONFLITO: " + " | ".join(novidades))
    else:
        print("Nenhuma vaga nova aproveitavel no momento.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
