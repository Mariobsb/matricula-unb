"""Entry do executável empacotado (PyInstaller).

Sobe o servidor local, tenta abrir a janela nativa (pywebview) e, se não houver,
abre o navegador padrão automaticamente. Use com build_exe/CI (build-exe.yml).

NOTA: em build "onefile" os arquivos de escrita (matricula.db, perfil-*, seu
dados_aluno.json) ficam na pasta temporária de extração — para uso pesado,
prefira a rota clonar + setup.bat, que é a suportada. Ver README.
"""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

PORTA = 8765


def _servir():
    import servidor  # objeto direto (import-string quebra em exe congelado)
    uvicorn.run(servidor.app, host="127.0.0.1", port=PORTA, log_level="warning")


def main() -> None:
    threading.Thread(target=_servir, daemon=True).start()
    time.sleep(2.0)
    url = f"http://127.0.0.1:{PORTA}/"
    try:
        import webview
        webview.create_window("Robô de Matrícula — UnB", url,
                              width=1500, height=950)
        webview.start()
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    print(f"Robô rodando em {url} — feche esta janela para sair.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
