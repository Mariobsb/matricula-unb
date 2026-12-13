"""Catalogo ao vivo: busca livre por codigo/nome e cadeia curso->depto->materia.

Le das paginas publicas do SIGAA (sem login), reaproveitando turmas.py e
prereq.py. Tudo com o curriculo local como fallback offline.
"""

from __future__ import annotations

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def deptos() -> dict[str, str]:
    return json.loads((RAIZ / "dados" / "deptos.json").read_text(encoding="utf-8"))


def curriculo() -> list[dict]:
    return json.loads(
        (RAIZ / "dados" / "curriculo_mecatronica.json").read_text(encoding="utf-8"))


def turmas_do_depto(depto: str, periodo: tuple[int, int] | None = None) -> list[dict]:
    """Turmas ofertadas na unidade no período (padrão: o período alvo), da
    consulta publica."""
    import sys
    sys.path.insert(0, str(RAIZ))
    from turmas import buscar, periodo_alvo
    return buscar(depto, "G", *(periodo or periodo_alvo()))


def buscar_livre(termo: str) -> list[dict]:
    """Busca por codigo ou nome no catalogo publico de componentes."""
    import re
    import sys

    import requests
    from bs4 import BeautifulSoup
    sys.path.insert(0, str(RAIZ))
    from common import UA
    from prereq import URL, _campos

    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    s.get("https://sigaa.unb.br/sigaa/public/home.jsf", timeout=40)
    r = s.get(URL, timeout=40)
    sopa = BeautifulSoup(r.text, "lxml")
    d = _campos(sopa.find("form"))
    d["form:nivel"] = "G"
    ehcod = bool(re.fullmatch(r"[A-Za-z]{2,5}\d{3,5}", termo.strip()))
    if ehcod:
        d["form:checkCodigo"] = "on"
        for k in d:
            if re.search(r"j_id_jsp_\d+_11$", k):
                d[k] = termo.strip().upper()
    else:
        d["form:checkNome"] = "on"
        for k in d:
            if re.search(r"j_id_jsp_\d+_13$", k):
                d[k] = termo.strip()
    d["form:btnBuscarComponentes"] = "Buscar Componentes"
    r2 = s.post(URL, data=d, timeout=60, headers={"Referer": URL})
    sopa2 = BeautifulSoup(r2.text, "lxml")
    tab = sopa2.find("table", class_="listagem")
    out = []
    if tab:
        for tr in tab.find_all("tr"):
            cols = [re.sub(r"\s+", " ", td.get_text(" ", strip=True))
                    for td in tr.find_all("td")]
            if len(cols) >= 3 and re.match(r"^[A-Z]{2,5}\d{3,5}$", cols[0]):
                out.append({"codigo": cols[0], "nome": cols[1], "tipo": cols[2]})
    return out
