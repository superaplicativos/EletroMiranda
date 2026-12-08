@echo off
echo === Instalador do Agente Autonomo Eletro Miranda ===
cd /d "%~dp0\.."

python --version >nul 2>&1
if errorlevel 1 (
  echo [ERRO] Python 3 nao encontrado. Instale em https://www.python.org/downloads/ marcando "Add Python to PATH".
  pause
  exit /b 1
)

echo [1/4] Instalando dependencias...
pip install -r local_agent\requirements_local.txt

echo [2/4] Instalando navegador Chromium do Playwright...
python -m playwright install chromium

echo [3/4] Abrindo Mercado Livre para voce logar UMA UNICA VEZ...
python local_agent\agent_ml.py --setup

echo [4/4] Agendando execucao diaria automatica as 06:00 no Windows...
schtasks /Create /SC DAILY /TN "EletroMirandaAgenteDiario" /TR "python \"%CD%\local_agent\agent_ml.py\"" /ST 06:00 /F

echo.
echo PRONTO! Todos os dias as 06:00 o agente vai atualizar precos, gerar links meli.la oficiais e publicar no GitHub.
pause
