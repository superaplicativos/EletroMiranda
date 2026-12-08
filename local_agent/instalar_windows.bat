@echo off
cd /d "%~dp0\.."
echo === Instalador do Agente Eletro Miranda ===
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_agendamento.ps1"
echo.
echo Se ainda nao fez login no Mercado Livre neste agente, rode login_mercadolivre.bat
pause
