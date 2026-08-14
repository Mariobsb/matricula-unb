"""Estado da aplicacao em SQLite (WAL): tarefas e eventos de auditoria."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

_ARQ = Path(__file__).resolve().parent / "matricula.db"
_lock = threading.Lock()
_con: sqlite3.Connection | None = None


def _conexao() -> sqlite3.Connection:
    global _con
    if _con is None:
        _con = sqlite3.connect(_ARQ, check_same_thread=False)
        _con.execute("PRAGMA journal_mode=WAL")
        _con.execute("""CREATE TABLE IF NOT EXISTS tarefas(
            id TEXT PRIMARY KEY, tipo TEXT, codigo TEXT, turmas TEXT,
            depto TEXT, estado TEXT, de_verdade INTEGER, auto INTEGER,
            detalhe TEXT, criado TEXT, atualizado TEXT)""")
        _con.execute("""CREATE TABLE IF NOT EXISTS eventos(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, tarefa_id TEXT,
            nivel TEXT, msg TEXT)""")
        _con.commit()
    return _con


def salvar_tarefa(t: dict) -> None:
    with _lock:
        c = _conexao()
        c.execute("""INSERT INTO tarefas VALUES(?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(id) DO UPDATE SET estado=excluded.estado,
                     detalhe=excluded.detalhe, atualizado=excluded.atualizado""",
                  (t["id"], t["tipo"], t["codigo"], json.dumps(t["turmas"]),
                   t.get("depto"), t["estado"], int(t.get("de_verdade", False)),
                   int(t.get("auto", False)),
                   json.dumps(t.get("detalhe", {}), ensure_ascii=False),
                   t.get("criado", datetime.now().isoformat(timespec="seconds")),
                   datetime.now().isoformat(timespec="seconds")))
        c.commit()


def listar_tarefas() -> list[dict]:
    with _lock:
        cur = _conexao().execute(
            "SELECT id,tipo,codigo,turmas,depto,estado,de_verdade,auto,"
            "detalhe,criado,atualizado FROM tarefas ORDER BY criado")
        out = []
        for r in cur.fetchall():
            out.append({"id": r[0], "tipo": r[1], "codigo": r[2],
                        "turmas": json.loads(r[3] or "[]"), "depto": r[4],
                        "estado": r[5], "de_verdade": bool(r[6]),
                        "auto": bool(r[7]),
                        "detalhe": json.loads(r[8] or "{}"),
                        "criado": r[9], "atualizado": r[10]})
        return out


def evento(tarefa_id: str | None, nivel: str, msg: str) -> dict:
    ts = datetime.now().isoformat(timespec="seconds")
    with _lock:
        c = _conexao()
        c.execute("INSERT INTO eventos(ts,tarefa_id,nivel,msg) VALUES(?,?,?,?)",
                  (ts, tarefa_id, nivel, msg))
        c.commit()
    return {"ts": ts, "tarefa_id": tarefa_id, "nivel": nivel, "msg": msg}


def listar_eventos(limite: int = 200) -> list[dict]:
    with _lock:
        cur = _conexao().execute(
            "SELECT ts,tarefa_id,nivel,msg FROM eventos ORDER BY id DESC LIMIT ?",
            (limite,))
        return [{"ts": r[0], "tarefa_id": r[1], "nivel": r[2], "msg": r[3]}
                for r in reversed(cur.fetchall())]
