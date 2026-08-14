"""Ponto de entrada do robo de matricula.

Sobe o servidor local (uvicorn) numa thread e abre a janela nativa (pywebview).
Sem janela (--web), apenas serve em http://127.0.0.1:8765 para abrir no navegador.
"""

from __future__ import annotations

import sys
import threading
import time

import uvicorn

PORTA = 8765


def _servir():
    uvicorn.run("servidor:app", host="127.0.0.1", port=PORTA, log_level="warning")


def main() -> int:
    modo_web = "--web" in sys.argv
    t = threading.Thread(target=_servir, daemon=True)
    t.start()
    time.sleep(1.5)  # deixa o uvicorn subir
    url = f"http://127.0.0.1:{PORTA}/"
    print(f"Robo de matricula rodando em {url}")

    if modo_web:
        print("Modo --web: abra a URL acima no navegador. Ctrl+C para sair.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    try:
        import webview
        webview.create_window("Robô de Matrícula — UnB", url,
                              width=1500, height=950)
        webview.start()
    except Exception as e:  # noqa: BLE001
        print(f"(janela nativa indisponivel: {type(e).__name__}); "
              f"abra {url} no navegador. Ctrl+C para sair.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
