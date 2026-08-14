"""Vigia as vagas das turmas de interesse, sem tocar na sessao do bot.

Usa so a consulta publica, entao nao disputa sessao com o bot que esta rodando.
Imprime uma linha por rodada e destaca mudancas.

    python vigia.py            # a cada 45s
    python vigia.py --seg 30
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from turmas import _buscar_uma_vez

# codigo -> (depto, [turmas de interesse])
ALVOS = {
    "ENM0120": ("449", ["02", "01", "03"]),
    "CIC0231": ("508", ["04", "03", "02"]),
    "ENM0128": ("449", ["02", "01"]),
    "ENE0068": ("443", ["04", "02", "01"]),
    "CIC0124": ("508", ["01", "03"]),
    "CIC0229": ("508", ["02", "01"]),
    "ENM0203": ("449", ["01"]),
}


def rodada() -> dict[str, int | None]:
    porto: dict[str, int | None] = {}
    deptos = sorted({d for d, _ in ALVOS.values()})
    for dep in deptos:
        try:
            linhas = _buscar_uma_vez(dep, "G", 2026, 2)
        except Exception:  # noqa: BLE001
            continue
        for t in linhas:
            cod = t["codigo"]
            if cod in ALVOS and ALVOS[cod][0] == dep:
                tur = t["turma"].strip()
                if tur in ALVOS[cod][1]:
                    porto[f"{cod} T{tur}"] = t["livres"]
    return porto


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", type=int, default=45)
    args = ap.parse_args()

    print(f"vigia iniciado - {len(ALVOS)} disciplinas, a cada {args.seg}s",
          flush=True)
    anterior: dict[str, int | None] = {}
    while True:
        t0 = time.time()
        try:
            atual = rodada()
        except Exception as e:  # noqa: BLE001
            print(f"[{datetime.now():%H:%M:%S}] erro: {type(e).__name__}",
                  flush=True)
            time.sleep(args.seg)
            continue

        if not atual:
            print(f"[{datetime.now():%H:%M:%S}] SIGAA sem resposta "
                  f"({time.time()-t0:.0f}s)", flush=True)
        else:
            partes, mudancas = [], []
            for chave in sorted(atual):
                v = atual[chave]
                antes = anterior.get(chave)
                seta = ""
                if antes is not None and v is not None and v != antes:
                    seta = f"({antes}->{v})"
                    mudancas.append(f"{chave} {seta}")
                partes.append(f"{chave}={v}{seta}")
            marca = "  *** " + " | ".join(mudancas) if mudancas else ""
            print(f"[{datetime.now():%H:%M:%S}] " + "  ".join(partes) + marca,
                  flush=True)
            anterior = atual

        time.sleep(max(args.seg - (time.time() - t0), 5))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("vigia encerrado")
