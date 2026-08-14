"""Extrai a estrutura curricular publica do SIGAA/UnB e monta o grafo do curso.

Fluxo (tudo publico, sem login), descoberto ao vivo em 13/08/2026:

  1. lista.jsf?nivel=G           -> lista de cursos (nome -> id do portal)
  2. curriculo.jsf?id=<curso>    -> estruturas curriculares do curso (versoes)
  3. postback JSF (formCurriculosCurso, id=<estruturaId>) -> detalhe da
     estrutura: componentes por Nivel (1o..No), Optativas e Complementares,
     no formato "CODIGO - NOME - CHh" + tipo.
  4. ficha de cada componente (reusa prereq.consultar) -> pre-requisitos.

O grafo gerado casa com o formato do fluxograma (courseData):
  {id, name, prereq[], level, hours, tipo, ementaLink}

Uso:
  python curriculo_scraper.py cursos                      # atualiza dados/cursos.json
  python curriculo_scraper.py grafo <cursoId> <slug> "<Nome do Curso>"
"""

from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from common import UA
import prereq

RAIZ = Path(__file__).resolve().parent
DIR_GRAFOS = RAIZ / "dados" / "grafos"
CACHE_PRE = RAIZ / "dados" / "cache_prereq.json"

BASE = "https://sigaa.unb.br/sigaa/public"
URL_LISTA = BASE + "/curso/lista.jsf"
URL_CURR = BASE + "/curso/curriculo.jsf"

_COD = re.compile(r"[A-Z]{2,5}\d{3,5}")
_LINHA_COMP = re.compile(r"^([A-Z]{2,5}\d{3,5})\s*-\s*(.+?)\s*-\s*(\d+)\s*h", re.I)


def _sessao() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    return s


def _campos(form) -> dict:
    """Campos ocultos + selects do form (inclui javax.faces.ViewState)."""
    d = {}
    if not form:
        return d
    for e in form.find_all(["input", "select"]):
        n = e.get("name")
        if not n or (e.get("type") or "").lower() == "submit":
            continue
        if e.name == "select":
            o = e.find("option", selected=True) or e.find("option")
            d[n] = o.get("value", "") if o else ""
        else:
            d[n] = e.get("value", "")
    return d


# ----------------------------------------------------------- cursos
def listar_cursos(usar_cache=True) -> list[dict]:
    """[{id, nome, grau, modalidade}] de todos os cursos de graduacao."""
    cache = RAIZ / "dados" / "cursos.json"
    if usar_cache and cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    s = _sessao()
    s.get(BASE + "/home.jsf", timeout=40)
    r = s.get(URL_LISTA, params={"nivel": "G", "aba": "p-graduacao"}, timeout=60)
    sopa = BeautifulSoup(r.text, "lxml")
    vistos, out = set(), []
    for a in sopa.select('a[href*="portal.jsf?id="]'):
        m = re.search(r"id=(\d+)", a.get("href", ""))
        if not m or m.group(1) in vistos:
            continue
        tr = a.find_parent("tr")
        tds = ([re.sub(r"\s+", " ", td.get_text(" ", strip=True))
                for td in tr.find_all("td")] if tr else [])
        nome = next((x for x in tds if x and not x.isspace()), "")
        if not nome:
            continue
        vistos.add(m.group(1))
        out.append({"id": m.group(1), "nome": nome,
                    "grau": tds[1] if len(tds) > 1 else "",
                    "modalidade": tds[2] if len(tds) > 2 else ""})
    out.sort(key=lambda c: c["nome"])
    if out:
        cache.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    return out


# ----------------------------------------------- estruturas do curso
def estruturas_do_curso(session, curso_id: str):
    """Devolve (sopa_do_form, base_fields, [estruturas]). Cada estrutura:
    {id, trigger, codigo, ano, ativa}."""
    session.get(BASE + "/home.jsf", timeout=40)
    r = session.get(URL_CURR, params={"lc": "pt_BR", "id": curso_id}, timeout=60)
    sopa = BeautifulSoup(r.text, "lxml")
    form = sopa.find("form", id="formCurriculosCurso")
    base = _campos(form)
    estruturas = []
    if form:
        for a in form.find_all("a"):
            titulo = (a.get("title") or "") + a.get_text(" ", strip=True)
            if "Visualizar Estrutura" not in titulo:
                continue
            oc = a.get("onclick") or ""
            mid = re.search(r"'id'\s*:\s*'(\d+)'", oc)
            mtr = re.search(r"\{'(formCurriculosCurso:[^']+)'", oc)
            if not mid or not mtr:
                continue
            tr = a.find_parent("tr")
            texto = re.sub(r"\s+", " ", tr.get_text(" ", strip=True)) if tr else ""
            mcod = re.search(r"Estrutura Curricular\s+([\w./-]+)", texto)
            mano = re.search(r"Criado em\s*(\d{4})", texto)
            estruturas.append({
                "id": mid.group(1), "trigger": mtr.group(1),
                "codigo": mcod.group(1) if mcod else "?",
                "ano": int(mano.group(1)) if mano else 0,
                "ativa": "Ativa" in texto})
    return sopa, base, estruturas


def _escolher_estrutura(estruturas: list[dict]) -> dict | None:
    if not estruturas:
        return None
    ativas = [e for e in estruturas if e["ativa"]] or estruturas
    return max(ativas, key=lambda e: e["ano"])


# --------------------------------------------- componentes por nivel
_MARCADOR_NIVEL = re.compile(r"(\d+)\s*[º°o]?\s*N[ií]vel", re.I)
# componente: "COD - NOME - CHh <Tipo>", com o tipo como palavra final da linha.
# O nome e nao-guloso e para no primeiro " - NNh <Tipo>".
_COMP = re.compile(
    r"([A-Z]{2,5}\d{3,5})\s*-\s*(.+?)\s*-\s*(\d+)\s*h\s*"
    r"(Obrigat[óo]ria|Optativa|Complementar\w*)", re.I)


def componentes_da_estrutura(session, curso_id: str, estrutura: dict) -> list[dict]:
    """Reabre o form (ViewState fresco), dispara o postback de visualizar a
    estrutura e parseia os componentes.

    O SIGAA nao poe "Nº Nível" em <tr> proprio (fica inline, com entidades HTML),
    e o tipo (Obrigatória/Optativa/Complementar) e a palavra final de cada linha.
    Por isso lemos o TEXTO decodificado linearmente: o tipo vem da propria linha
    e o nivel e o ultimo marcador "Nº Nível" antes da posicao do componente.
    Optativas aparecem ANTES do "1º Nível" — ficam com nivel 0.
    """
    _, base, _ = estruturas_do_curso(session, curso_id)
    d = dict(base)
    d[estrutura["trigger"]] = estrutura["trigger"]
    d["id"] = estrutura["id"]
    r = session.post(URL_CURR, data=d, timeout=90,
                     headers={"Referer": URL_CURR})
    sopa = BeautifulSoup(r.text, "lxml")
    cont = sopa.find("form", id="formulario") or sopa.body or sopa
    texto = re.sub(r"\s+", " ", cont.get_text(" "))

    niveis = [(m.start(), int(m.group(1))) for m in _MARCADOR_NIVEL.finditer(texto)]

    def _nivel_em(pos: int) -> int:
        n = 0
        for p, lv in niveis:
            if p <= pos:
                n = lv
            else:
                break
        return n

    comps, vistos = [], set()
    for m in _COMP.finditer(texto):
        cod = m.group(1).upper()
        if cod in vistos:
            continue
        vistos.add(cod)
        tp = m.group(4).lower()
        tipo = ("obrigatoria" if tp.startswith("obrigat")
                else "optativa" if tp.startswith("optativa")
                else "complementar")
        comps.append({"codigo": cod, "nome": m.group(2).strip().title(),
                      "ch": int(m.group(3)), "tipo": tipo,
                      "nivel": _nivel_em(m.start()) if tipo == "obrigatoria" else 0})
    return comps


# -------------------------------------------------- pre-requisitos
def _cache_pre() -> dict:
    if CACHE_PRE.exists():
        try:
            return json.loads(CACHE_PRE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def _pre_de(codigo: str, cache: dict) -> str:
    if codigo in cache:
        return cache[codigo]
    info = prereq.consultar(codigo)
    expr = (info or {}).get("pre", "") or ""
    cache[codigo] = expr
    return expr


# ----------------------------------------------------- montar grafo
def construir_grafo(curso_id: str, nome_curso: str,
                    prereq_optativas=False, progresso=lambda *a: None) -> dict:
    s = _sessao()
    progresso("estruturas", f"lendo estruturas de {nome_curso}")
    _, _, estruturas = estruturas_do_curso(s, curso_id)
    est = _escolher_estrutura(estruturas)
    if not est:
        raise RuntimeError("nenhuma estrutura curricular encontrada")
    progresso("componentes", f"estrutura {est['codigo']} ({est['ano']}) — lendo componentes")
    comps = componentes_da_estrutura(s, curso_id, est)
    if not comps:
        raise RuntimeError("estrutura sem componentes (postback pode ter falhado)")

    ids = {c["codigo"] for c in comps}
    alvos = [c for c in comps if prereq_optativas or c["tipo"] == "obrigatoria"]
    progresso("prereq", f"{len(comps)} componentes; buscando pré-requisitos de {len(alvos)}")

    cache = _cache_pre()
    def _um(c):
        return c["codigo"], _pre_de(c["codigo"], cache)
    pre_por_cod = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        for i, (cod, expr) in enumerate(ex.map(_um, alvos), 1):
            pre_por_cod[cod] = expr
            if i % 10 == 0:
                progresso("prereq", f"pré-requisitos: {i}/{len(alvos)}")
    CACHE_PRE.write_text(json.dumps(cache, ensure_ascii=False, indent=0),
                         encoding="utf-8")

    nodes = []
    for c in comps:
        expr = pre_por_cod.get(c["codigo"], "")
        pre = sorted({p for p in _COD.findall(expr.upper())
                      if p in ids and p != c["codigo"]})
        nodes.append({
            "id": c["codigo"], "name": c["nome"], "prereq": pre,
            "level": c["nivel"], "hours": c["ch"], "tipo": c["tipo"],
            "ementa": "",
            "ementaLink": BASE + "/componentes/consultar_componentes.jsf"})

    return {
        "curso": nome_curso, "cursoId": str(curso_id),
        "estrutura": est["codigo"], "estruturaAno": est["ano"],
        "atualizado_em": datetime.now().isoformat(timespec="seconds"),
        "n_obrigatorias": sum(1 for c in comps if c["tipo"] == "obrigatoria"),
        "n_optativas": sum(1 for c in comps if c["tipo"] != "obrigatoria"),
        "nodes": nodes,
    }


def salvar_grafo(slug: str, grafo: dict) -> Path:
    DIR_GRAFOS.mkdir(parents=True, exist_ok=True)
    p = DIR_GRAFOS / f"{slug}.json"
    p.write_text(json.dumps(grafo, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def slugify(nome: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "curso"


def listar_grafos() -> list[dict]:
    """Resumo dos grafos ja salvos, para o seletor da GUI."""
    if not DIR_GRAFOS.exists():
        return []
    out = []
    for p in sorted(DIR_GRAFOS.glob("*.json")):
        try:
            g = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        out.append({"slug": p.stem, "curso": g.get("curso", p.stem),
                    "cursoId": g.get("cursoId", ""),
                    "estrutura": g.get("estrutura", ""),
                    "estruturaAno": g.get("estruturaAno", ""),
                    "atualizado_em": g.get("atualizado_em", ""),
                    "n_obrigatorias": g.get("n_obrigatorias", 0),
                    "n_optativas": g.get("n_optativas", 0)})
    return out


def carregar_grafo(slug: str) -> dict | None:
    p = DIR_GRAFOS / f"{slug}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _log(fase, msg):
    print(f"  [{fase}] {msg}", flush=True)


def main(argv):
    if len(argv) >= 1 and argv[0] == "cursos":
        cs = listar_cursos(usar_cache=False)
        print(f"{len(cs)} cursos salvos em dados/cursos.json")
        return 0
    if len(argv) >= 4 and argv[0] == "grafo":
        _, curso_id, slug, nome = argv[0], argv[1], argv[2], " ".join(argv[3:])
        t0 = time.time()
        g = construir_grafo(curso_id, nome, progresso=_log)
        p = salvar_grafo(slug, g)
        print(f"OK: {g['n_obrigatorias']} obrig + {g['n_optativas']} optativas, "
              f"{len(g['nodes'])} nós em {time.time()-t0:.0f}s → {p}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
