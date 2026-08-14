"""Notificacoes: toast do Windows (sem dependencia extra) + Telegram opcional.

Toast usa NotifyIcon do .NET via PowerShell — funciona no Windows 10/11 sem
instalar nada. Telegram so dispara se dados/notif.json tiver token e chat_id.
"""

from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
_CFG = RAIZ / "dados" / "notif.json"


def config() -> dict:
    if _CFG.exists():
        return json.loads(_CFG.read_text(encoding="utf-8"))
    return {"toast": True, "telegram_token": "", "telegram_chat": ""}


def salvar_config(d: dict) -> None:
    _CFG.parent.mkdir(exist_ok=True)
    _CFG.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


_PS = r'''
Add-Type -AssemblyName System.Windows.Forms
$n = New-Object System.Windows.Forms.NotifyIcon
$n.Icon = [System.Drawing.SystemIcons]::Information
$n.Visible = $true
$n.BalloonTipTitle = $env:CK_TITULO
$n.BalloonTipText  = $env:CK_TEXTO
$n.ShowBalloonTip(8000)
Start-Sleep -Milliseconds 8500
$n.Dispose()
'''


def _toast(titulo: str, texto: str) -> None:
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", _PS],
            env={"CK_TITULO": titulo[:60], "CK_TEXTO": texto[:200],
                 "SystemRoot": __import__("os").environ.get("SystemRoot", "")},
            creationflags=0x08000000)  # CREATE_NO_WINDOW
    except Exception:  # noqa: BLE001
        pass


def _telegram(cfg: dict, texto: str) -> None:
    tok, chat = cfg.get("telegram_token"), cfg.get("telegram_chat")
    if not tok or not chat:
        return
    try:
        import requests
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": texto}, timeout=10)
    except Exception:  # noqa: BLE001
        pass


def notificar(titulo: str, texto: str) -> None:
    """Nao bloqueia: dispara toast e Telegram em background."""
    cfg = config()

    def _run():
        if cfg.get("toast", True):
            _toast(titulo, texto)
        _telegram(cfg, f"{titulo}\n{texto}")

    threading.Thread(target=_run, daemon=True).start()


def testar() -> None:
    notificar("Robô de Matrícula", "Notificação de teste — está funcionando.")
