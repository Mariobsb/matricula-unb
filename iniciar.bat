@echo off
REM Liga o robo de matricula (janela nativa). Use "iniciar.bat web" para modo navegador.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if "%1"=="web" (
  python app.py --web
) else (
  python app.py
)
pause
