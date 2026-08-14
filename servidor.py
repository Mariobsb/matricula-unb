"""Servidor local: serve o cockpit e faz a ponte GUI <-> orquestrador via WS.

Bind exclusivo em 127.0.0.1 (inacessivel pela rede por construcao).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

import calendario
import credenciais
import curriculo_scraper
import notificador
import persistencia
from dominio import catalogo
from orquestrador import Orquestrador, _depto_de

RAIZ = Path(__file__).resolve().parent
COCKPIT = RAIZ / "gui" / "fluxograma_cockpit.html"

app = FastAPI()
_clientes: set[WebSocket] = set()
_orq: Orquestrador | None = None


async def _broadcast(msg: dict):
    mortos = []
    for ws in list(_clientes):
        try:
            await ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            mortos.append(ws)
    for ws in mortos:
        _clientes.discard(ws)


@app.on_event("startup")
async def _startup():
    global _orq
    _orq = Orquestrador(_broadcast)
    await _orq.iniciar()


_ANCORA_GRAFO = "const courseData = (typeof window!=='undefined' && window.__GRAFO_NODES__) || ["


@app.get("/", response_class=HTMLResponse)
async def index(grafo: str | None = None):
    html = COCKPIT.read_text(encoding="utf-8")
    if grafo:
        g = curriculo_scraper.carregar_grafo(grafo)
        if g:
            # o fluxo desenha as OBRIGATORIAS (nivel>=1); optativas ficam no
            # arquivo mas fora do grafo por semestre.
            nodes = [n for n in g.get("nodes", []) if (n.get("level") or 0) >= 1]
            meta = {"slug": grafo, "curso": g.get("curso", grafo),
                    "estrutura": g.get("estrutura", ""),
                    "estruturaAno": g.get("estruturaAno", ""),
                    "atualizado_em": g.get("atualizado_em", "")}
            inj = ("window.__GRAFO_NODES__ = "
                   + json.dumps(nodes, ensure_ascii=False)
                   + "; window.__GRAFO_META__ = "
                   + json.dumps(meta, ensure_ascii=False) + ";\n")
            html = html.replace(_ANCORA_GRAFO, inj + _ANCORA_GRAFO, 1)
    return html


def _snapshot() -> dict:
    a = _orq.aluno if _orq else None
    contas = credenciais.listar()
    return {
        "tipo": "ola_ok",
        "aluno": {"nome": a.dados.get("nome"), "matricula": a.dados.get("matricula"),
                  "curso": a.dados.get("curso")} if a else {},
        "grade": a.grade if a else {},
        "cursando": a.cursando if a else {},
        # para cada disciplina cursada, quais co-requisitos MATRICULADOS o SIGAA
        # derrubaria junto se ela fosse removida (aviso antes de remover/trancar)
        "coreq_avisos": ({c: [x for x in a.corequisitos_afetados(c) if a.status(x)]
                          for c in a.cursando} if a else {}),
        "aprovadas": sorted(a.aprovadas) if a else [],
        "curriculo": catalogo.curriculo(),
        "interesses": a.interesses if a else [],
        "tarefas": _orq.tarefas if _orq else {},
        "eventos": persistencia.listar_eventos(80),
        "calendario": calendario.situacao(),
        "deptos": catalogo.deptos(),
        "contas": contas["contas"],
        "conta_ativa": contas["ativa"],
        "saude": _orq.saude if _orq else {},
        "n_atuadores": _orq.n_atuadores if _orq else 0,
        "notif": {k: (bool(v) if "token" in k or "chat" in k else v)
                  for k, v in notificador.config().items()},
        "grafos": curriculo_scraper.listar_grafos(),
    }


_ORIGENS_OK = {f"http://127.0.0.1:{8765}", f"http://localhost:{8765}"}


@app.websocket("/ws")
async def ws(sock: WebSocket):
    # so aceita conexao do proprio cockpit local: bloqueia outra aba/processo
    # cross-origin de disparar uma matricula sem passar pela tela (achado da
    # revisao). Origin ausente = cliente nativo/pywebview, permitido.
    origem = sock.headers.get("origin")
    if origem is not None and origem not in _ORIGENS_OK:
        await sock.close(code=4403)
        return
    await sock.accept()
    _clientes.add(sock)
    try:
        await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
        while True:
            msg = json.loads(await sock.receive_text())
            await _tratar(sock, msg)
    except WebSocketDisconnect:
        _clientes.discard(sock)
    except Exception:  # noqa: BLE001
        _clientes.discard(sock)


async def _tratar(sock: WebSocket, msg: dict):
    acao = msg.get("acao")
    if acao == "criar_tarefa":
        await _orq.criar_tarefa(msg.get("dados", {}))
    elif acao == "cancelar":
        await _orq.cancelar(msg.get("id", ""))
    elif acao == "executar":
        await _orq.executar(msg.get("id", ""))
    elif acao == "conta_adicionar":
        d = msg.get("dados", {})
        try:
            credenciais.adicionar(d.get("matricula", ""), d.get("nome", ""),
                                  d.get("login", ""), d.get("senha", ""),
                                  d.get("cpf", ""), d.get("nascimento", ""),
                                  ativar=bool(d.get("ativar", True)))
            if d.get("ativar", True):
                await _orq.trocar_conta(d.get("matricula", ""))
            await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            await sock.send_text(json.dumps(
                {"tipo": "erro", "msg": f"não salvei a conta: {type(e).__name__}"}))
    elif acao == "conta_ativar":
        if await _orq.trocar_conta(msg.get("matricula", "")):
            await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
    elif acao == "conta_remover":
        credenciais.remover(msg.get("matricula", ""))
        await _orq.trocar_conta(credenciais.ativa() or "")
        await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
    elif acao == "otimizar":
        await _orq.otimizar(msg.get("desejos", []))
    elif acao == "notif_salvar":
        cfg = notificador.config()
        d = msg.get("dados", {})
        cfg["toast"] = bool(d.get("toast", True))
        if d.get("telegram_token"):
            cfg["telegram_token"] = d["telegram_token"]
        if d.get("telegram_chat"):
            cfg["telegram_chat"] = d["telegram_chat"]
        notificador.salvar_config(cfg)
        await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
    elif acao == "notif_testar":
        notificador.testar()
    elif acao == "historico":
        await sock.send_text(json.dumps(
            {"tipo": "historico", "eventos": persistencia.listar_eventos(300)},
            ensure_ascii=False))
    elif acao == "config_atuadores":
        _orq.set_atuadores(int(msg.get("n", 3)))
    elif acao == "buscar_catalogo":
        termo = (msg.get("termo") or "").strip()
        try:
            res = await asyncio.to_thread(catalogo.buscar_livre, termo)
        except Exception as e:  # noqa: BLE001
            res = []
            await sock.send_text(json.dumps(
                {"tipo": "erro", "msg": f"busca falhou: {type(e).__name__}"}))
        await sock.send_text(json.dumps(
            {"tipo": "catalogo", "termo": termo, "resultados": res},
            ensure_ascii=False))
    elif acao == "turmas_depto":
        dep = msg.get("depto", "")
        try:
            res = await asyncio.to_thread(catalogo.turmas_do_depto, dep)
        except Exception:  # noqa: BLE001
            res = []
        await sock.send_text(json.dumps(
            {"tipo": "turmas_depto", "depto": dep, "resultados": res},
            ensure_ascii=False))
    elif acao == "turmas_materia":
        cod = (msg.get("codigo") or "").upper()
        dep = msg.get("depto") or _depto_de(cod, None)
        res, aval = [], {}
        if dep:
            try:
                todas = await asyncio.to_thread(catalogo.turmas_do_depto, dep)
                res = [r for r in todas if r["codigo"] == cod]
            except Exception:  # noqa: BLE001
                res = []
        # anexa: cabe na grade do aluno? (choque com o que ele ja cursa)
        a = _orq.aluno if _orq else None
        for r in res:
            r["choque"] = a.checar_horario(r["horario"]) if a else None
        await sock.send_text(json.dumps(
            {"tipo": "turmas_materia", "codigo": cod, "depto": dep,
             "resultados": res}, ensure_ascii=False))
    elif acao == "cursos_listar":
        try:
            cursos = await asyncio.to_thread(curriculo_scraper.listar_cursos, True)
        except Exception:  # noqa: BLE001
            cursos = []
        await sock.send_text(json.dumps(
            {"tipo": "cursos_lista", "cursos": cursos}, ensure_ascii=False))
    elif acao == "grafos_listar":
        await sock.send_text(json.dumps(
            {"tipo": "grafos", "grafos": curriculo_scraper.listar_grafos()},
            ensure_ascii=False))
    elif acao in ("grafo_criar", "grafo_atualizar"):
        # extrai a estrutura curricular do SIGAA e monta/atualiza o grafo.
        # Bloqueante (~20-40s); avisa começo e fim pela GUI.
        if acao == "grafo_atualizar":
            slug = msg.get("slug", "")
            g0 = curriculo_scraper.carregar_grafo(slug)
            if not g0:
                await sock.send_text(json.dumps(
                    {"tipo": "grafo_erro", "msg": "grafo não encontrado"}))
                return
            curso_id, nome = g0.get("cursoId", ""), g0.get("curso", slug)
        else:
            curso_id = str(msg.get("cursoId", "")).strip()
            nome = (msg.get("nome") or "").strip()
            slug = curriculo_scraper.slugify(nome or curso_id)
        if not curso_id:
            await sock.send_text(json.dumps(
                {"tipo": "grafo_erro", "msg": "curso inválido"}))
            return
        await _broadcast({"tipo": "grafo_status", "slug": slug, "fase": "inicio",
                          "msg": f"extraindo estrutura de {nome} do SIGAA…"})
        try:
            g = await asyncio.to_thread(
                curriculo_scraper.construir_grafo, curso_id, nome)
            await asyncio.to_thread(curriculo_scraper.salvar_grafo, slug, g)
            await sock.send_text(json.dumps(
                {"tipo": "grafo_pronto", "slug": slug, "curso": nome,
                 "n_obrigatorias": g.get("n_obrigatorias", 0),
                 "n_optativas": g.get("n_optativas", 0),
                 "grafos": curriculo_scraper.listar_grafos()}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            await sock.send_text(json.dumps(
                {"tipo": "grafo_erro", "slug": slug,
                 "msg": f"falha ao montar o grafo: {type(e).__name__}: {e}"},
                ensure_ascii=False))
    elif acao == "atualizar_agora":
        # botao Atualizar: (1) lê a matrícula REAL do SIGAA e atualiza a agenda,
        # (2) força uma verificação imediata das automações, (3) devolve o estado.
        await _broadcast({"tipo": "sync_status", "fase": "inicio",
                          "msg": "sincronizando sua matrícula com o SIGAA…"})
        try:
            await _orq.sincronizar_matricula()
        except Exception:  # noqa: BLE001
            pass
        try:
            await _orq.verificar_agora()
        except Exception:  # noqa: BLE001
            pass
        await _broadcast({"tipo": "sync_status", "fase": "fim"})
        await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
    elif acao == "snapshot":
        await sock.send_text(json.dumps(_snapshot(), ensure_ascii=False))
