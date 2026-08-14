@echo off
REM ===================================================================
REM  Robo de Matricula SIGAA/UnB - instalacao (rode UMA vez)
REM  Precisa de Python 3.11+ instalado (https://www.python.org/downloads/)
REM ===================================================================
setlocal
cd /d "%~dp0"

echo [1/4] Criando ambiente virtual (.venv)...
python -m venv .venv || (echo ERRO: Python nao encontrado no PATH. Instale o Python 3.11+ e marque "Add to PATH". & pause & exit /b 1)

echo [2/4] Instalando dependencias...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo ERRO ao instalar dependencias. & pause & exit /b 1)

echo [3/4] Baixando o navegador do Playwright (Chromium, ~150 MB)...
python -m playwright install chromium

echo [4/4] Montando a interface...
python build_cockpit.py

echo.
echo ============================================================
echo  Pronto! Para rodar: iniciar.bat
echo  Na primeira vez, cadastre sua conta no cofre (botao Contas).
echo ============================================================
pause
