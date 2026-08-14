"""Monta gui/fluxograma_cockpit.html = fluxograma base + addon (antes de </body>).

Aditivo: o fluxograma original nunca e modificado. Rode sempre que o addon mudar.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
base = (RAIZ / "gui" / "fluxograma_base.html").read_text(encoding="utf-8")
addon = (RAIZ / "gui" / "cockpit_addon.html").read_text(encoding="utf-8")

if "</body>" not in base:
    raise SystemExit("fluxograma base sem </body>")
saida = base.replace("</body>", addon + "\n</body>")
(RAIZ / "gui" / "fluxograma_cockpit.html").write_text(saida, encoding="utf-8")
print(f"cockpit montado: {len(saida)} bytes")
