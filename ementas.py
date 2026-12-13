"""Ementas oficiais das disciplinas, lidas da ficha PUBLICA do componente no SIGAA.

Sem login. Cada ementa baixada fica em cache local (dados/ementas.json), então
abrir o modal de uma disciplina já consultada é instantâneo e funciona offline.

    python ementas.py ENE0082 MAT0025          # mostra e guarda no cache
    python ementas.py --curso mecatronica      # baixa as que faltam do curso inteiro
    python ementas.py --curso mecatronica --forcar

A página /ementas?grafo=<slug> do servidor lista as ementas do curso para ler,
buscar e imprimir/salvar em PDF.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import prereq

RAIZ = Path(__file__).resolve().parent
CACHE = RAIZ / "dados" / "ementas.json"
INTERVALO_S = 1.0          # gentileza com o SIGAA: no máximo ~1 ficha por segundo

_lock = threading.Lock()
_CODIGO = re.compile(r"^[A-Z]{2,5}\d{3,5}$")


# ---------------------------------------------------------------- cache
def _ler_cache() -> dict:
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _gravar_cache(d: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True),
                   encoding="utf-8")
    tmp.replace(CACHE)


def do_cache(codigo: str) -> dict | None:
    with _lock:
        return _ler_cache().get(codigo.upper())


def todas_do_cache() -> dict:
    with _lock:
        return _ler_cache()


# ---------------------------------------------------------------- SIGAA
def baixar(codigo: str) -> dict | None:
    """Lê a ficha pública e devolve {codigo, nome, ementa, ...}. None = falha de
    rede/SIGAA (não vai para o cache; tenta de novo depois). Ficha sem ementa
    cadastrada volta com ementa '' e sem_ementa=True (essa vai para o cache)."""
    codigo = codigo.strip().upper()
    if not _CODIGO.match(codigo):
        return None
    info = prereq.consultar(codigo)
    # sem nome = não era a ficha (o SIGAA devolveu outra página): não grava
    # "sem ementa" no cache por causa de uma falha
    if not info or not (info.get("nome_completo") or info.get("nome")) \
            or (info.get("codigo") or "").upper() != codigo:
        return None
    ementa = (info.get("ementa") or "").strip()
    out = {"codigo": codigo, "nome": info.get("nome_completo") or info.get("nome", ""),
           "ementa": ementa, "ch": info.get("ch", ""),
           "pre": info.get("pre", ""), "co": info.get("co", ""),
           "equiv": info.get("equiv", ""),
           "baixado_em": datetime.now().isoformat(timespec="seconds")}
    for extra in ("objetivos", "conteudo", "bibliografia"):
        if info.get(extra):
            out[extra] = info[extra]
    if not ementa:
        out["sem_ementa"] = True
    return out


def obter(codigo: str, forcar: bool = False) -> dict | None:
    """Cache primeiro; baixa do SIGAA se faltar (ou se forcar)."""
    codigo = codigo.strip().upper()
    if not forcar:
        c = do_cache(codigo)
        if c:
            return c
    e = baixar(codigo)
    if e:
        with _lock:
            d = _ler_cache()
            d[codigo] = e
            _gravar_cache(d)
    return e


def codigos_do_grafo(g: dict) -> list[str]:
    """Obrigatórias por semestre e depois optativas, sem repetir."""
    nodes = [n for n in g.get("nodes", []) if n.get("id")]
    nodes.sort(key=lambda n: ((n.get("level") or 0) < 1, n.get("level") or 0,
                              str(n.get("id"))))
    vistos, out = set(), []
    for n in nodes:
        c = str(n["id"]).upper()
        if c not in vistos and _CODIGO.match(c):
            vistos.add(c)
            out.append(c)
    return out


def baixar_lote(codigos: list[str], forcar: bool = False, progresso=None,
                parar: threading.Event | None = None) -> dict:
    """Baixa as ementas que faltam (ou todas, se forcar), uma por vez.
    progresso(feitas, total, codigo, ok) é chamado a cada ficha."""
    cache = todas_do_cache()
    alvo = [c for c in codigos if forcar or c not in cache]
    ok, falhas = 0, []
    for i, c in enumerate(alvo, 1):
        if parar is not None and parar.is_set():
            break
        t0 = time.monotonic()
        e = obter(c, forcar=True)
        if e:
            ok += 1
        else:
            falhas.append(c)
        if progresso:
            progresso(i, len(alvo), c, bool(e))
        espera = INTERVALO_S - (time.monotonic() - t0)
        if espera > 0 and i < len(alvo):
            time.sleep(espera)
    return {"total_curso": len(codigos), "ja_tinha": len(codigos) - len(alvo),
            "baixadas": ok, "falhas": falhas}


# ---------------------------------------------------------------- página
def _bloco(rotulo: str, texto: str) -> str:
    if not texto:
        return ""
    # blocos separados por linha em branco viram parágrafos; dentro do bloco as
    # quebras simples ficam (white-space: pre-line no CSS)
    paras = "".join(f"<p>{html.escape(p.strip())}</p>"
                    for p in re.split(r"\n\s*\n", texto) if p.strip())
    return f'<div class="sec"><h4>{rotulo}</h4>{paras}</div>'


def pagina_html(g: dict | None, slug: str, titulo: str) -> str:
    """Página autocontida com as ementas do curso (lida do cache)."""
    cache = todas_do_cache()
    grupos: dict[str, list[dict]] = {}
    ordem: list[str] = []
    nodes = (g or {}).get("nodes", [])
    por_id = {str(n.get("id", "")).upper(): n for n in nodes}
    for c in codigos_do_grafo(g or {"nodes": []}):
        n = por_id.get(c, {})
        lv = n.get("level") or 0
        grupo = f"{lv}º semestre" if lv >= 1 else "Optativas"
        if grupo not in grupos:
            grupos[grupo] = []
            ordem.append(grupo)
        grupos[grupo].append({"codigo": c, "nome": n.get("name", c),
                              "hours": n.get("hours", ""), "e": cache.get(c)})
    total = sum(len(v) for v in grupos.values())
    com = sum(1 for v in grupos.values() for x in v if x["e"] and x["e"].get("ementa"))
    falta = sum(1 for v in grupos.values() for x in v if not x["e"])

    secoes = []
    for grupo in ordem:
        itens = []
        for x in grupos[grupo]:
            e = x["e"] or {}
            nome = x["nome"] if x["nome"] and x["nome"] != x["codigo"] else (e.get("nome") or x["codigo"])
            if not x["e"]:
                corpo = '<p class="falta">Ainda não baixada.</p>'
            elif not e.get("ementa"):
                corpo = '<p class="falta">O SIGAA não tem ementa cadastrada para este componente.</p>'
            else:
                corpo = (_bloco("Ementa", e["ementa"]) + _bloco("Objetivos", e.get("objetivos", ""))
                         + _bloco("Conteúdo programático", e.get("conteudo", ""))
                         + _bloco("Bibliografia", e.get("bibliografia", "")))
            meta = " · ".join(v for v in (f"{x['hours']}h" if x["hours"] else "",
                                          f"pré-requisito: {e['pre']}" if e.get("pre") else "")
                              if v)
            itens.append(
                f'<article id="{x["codigo"]}" data-busca="{html.escape((x["codigo"] + " " + nome + " " + e.get("ementa", "")).lower())}">'
                f'<h3><span class="cod">{x["codigo"]}</span> {html.escape(nome)}</h3>'
                f'<div class="meta">{html.escape(meta)}</div>{corpo}</article>')
        secoes.append(f'<section><h2>{html.escape(grupo)}</h2>{"".join(itens)}</section>')

    aviso = ""
    if falta:
        aviso = (f'<div class="aviso" id="aviso">{falta} de {total} ementas ainda não foram baixadas. '
                 f'<button id="baixar">Baixar agora do SIGAA</button> '
                 f'<span id="prog"></span></div>')
    return _MODELO.format(
        titulo=html.escape(titulo), slug=html.escape(slug), total=total, com=com,
        aviso=aviso, secoes="".join(secoes),
        slug_js=json.dumps(slug))


_MODELO = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ementas — {titulo}</title>
<style>
:root{{--tx:#1f2933;--sf:#5b6670;--ln:#e4ddd3;--bg:#fffdf8;--ac:#0f766e}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--tx);font:15px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif}}
header{{position:sticky;top:0;z-index:2;background:#fffdf8ee;backdrop-filter:blur(6px);border-bottom:1px solid var(--ln);padding:12px 20px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}}
header h1{{font-size:17px;margin:0 12px 0 0}} header .n{{color:var(--sf);font-size:13px}}
header input{{flex:1 1 220px;border:1px solid var(--ln);border-radius:8px;padding:7px 10px;font-size:14px;background:#fff}}
button{{border:1px solid var(--ln);background:#fff;border-radius:8px;padding:6px 12px;font-size:13px;cursor:pointer}}
button:hover{{border-color:var(--ac)}}
main{{max-width:860px;margin:0 auto;padding:10px 20px 60px}}
h2{{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--ac);margin:30px 0 6px;padding-bottom:4px;border-bottom:2px solid var(--ln)}}
article{{padding:14px 0;border-bottom:1px solid var(--ln);scroll-margin-top:96px}}
article h3{{margin:0;font-size:16px}} .cod{{font:600 12.5px ui-monospace,Consolas,monospace;color:var(--sf);margin-right:4px}}
.meta{{color:var(--sf);font-size:12.5px;margin:2px 0 6px}}
.sec h4{{margin:10px 0 2px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--sf)}}
.sec p{{margin:0 0 8px;max-width:72ch;white-space:pre-line}}
.falta{{color:#9a6b1f;font-style:italic}}
.aviso{{background:#fff7e6;border:1px solid #f3d9a4;border-radius:10px;padding:10px 14px;margin:14px 0;font-size:14px}}
.oculto{{display:none}}
@media print{{header{{position:static}} header input,header button,.aviso{{display:none}} article{{break-inside:avoid}}}}
</style></head><body>
<header><h1>Ementas — {titulo}</h1><span class="n">{com} de {total} com ementa</span>
<input id="q" type="search" placeholder="Filtrar por código, nome ou palavra da ementa…">
<button onclick="print()">Imprimir / salvar PDF</button></header>
<main>{aviso}{secoes}</main>
<script>
const q=document.getElementById('q');
q.addEventListener('input',()=>{{const t=q.value.trim().toLowerCase();
  document.querySelectorAll('article').forEach(a=>a.classList.toggle('oculto',!!t&&!a.dataset.busca.includes(t)));
  document.querySelectorAll('section').forEach(s=>s.classList.toggle('oculto',![...s.querySelectorAll('article')].some(a=>!a.classList.contains('oculto'))));}});
if(location.hash){{const a=document.getElementById(location.hash.slice(1)); if(a)a.scrollIntoView();}}
const b=document.getElementById('baixar');
if(b)b.onclick=()=>{{b.disabled=true; const p=document.getElementById('prog');
  const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws');
  ws.onopen=()=>ws.send(JSON.stringify({{acao:'ementas_baixar',slug:{slug_js}}}));
  ws.onmessage=ev=>{{const m=JSON.parse(ev.data);
    if(m.tipo==='ementas_status'&&m.slug==={slug_js})p.textContent=m.msg;
    else if(m.tipo==='ementas_pronto'&&m.slug==={slug_js}){{p.textContent='pronto — recarregando…'; setTimeout(()=>location.reload(),600);}}
    else if(m.tipo==='ementas_erro'){{p.textContent=m.msg; b.disabled=false;}}}};
  ws.onerror=()=>{{p.textContent='sem conexão com o robô'; b.disabled=false;}};}};
</script></body></html>"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("codigos", nargs="*")
    ap.add_argument("--curso", help="slug do grafo (dados/grafos/<slug>.json)")
    ap.add_argument("--forcar", action="store_true", help="baixa de novo mesmo com cache")
    a = ap.parse_args(argv)
    if a.curso:
        import curriculo_scraper
        g = curriculo_scraper.carregar_grafo(a.curso)
        if not g:
            print(f"grafo '{a.curso}' não encontrado", file=sys.stderr)
            return 2
        cods = codigos_do_grafo(g)
        r = baixar_lote(cods, a.forcar, lambda i, n, c, ok: print(
            f"  [{i}/{n}] {c} {'ok' if ok else 'FALHOU'}", flush=True))
        print(json.dumps(r, ensure_ascii=False))
        return 0 if not r["falhas"] else 1
    for c in a.codigos:
        e = obter(c, a.forcar)
        if not e:
            print(f"{c}: falhou")
            continue
        print(f"\n{e['codigo']} — {e['nome']}\n{e['ementa'] or '(sem ementa cadastrada)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
