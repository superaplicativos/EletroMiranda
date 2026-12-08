@echo off
cd /d "%~dp0\.."
echo Rodando o agente com janela visivel, SEM publicar no GitHub...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_agent.ps1" --visible --no-push
echo Codigo de saida: %ERRORLEVEL%
for /f "delims=" %%f in ('dir /b /o-d "%~dp0..\logs\agente_*.log"') do (type "%~dp0..\logs\%%f" & goto fim)
:fim
pause
