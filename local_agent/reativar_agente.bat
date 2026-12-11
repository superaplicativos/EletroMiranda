@echo off
cd /d "%~dp0\.."
echo === Reativando o agente Eletro Miranda ===
git fetch origin main
git rebase --abort >nul 2>&1
git merge --abort >nul 2>&1
git stash clear
git reset --hard origin/main
echo Copiando a versao nova do agente...
xcopy /y /q "%~dp0_novo\*.*" "%~dp0" >nul
move /y "%~dp0INSTRUCOES_PARA_IA.md" "INSTRUCOES_PARA_IA.md" >nul
if exist "%~dp0_disabled" git rm -r -q local_agent/_disabled
if exist "%~dp0_disabled" rmdir /s /q "%~dp0_disabled"
git add local_agent INSTRUCOES_PARA_IA.md
git rm -r -q --cached local_agent/_novo >nul 2>&1
git commit -q -m "Reativa agente: sincroniza antes de gerar, preserva produtos do site, valida antes de publicar"
git push origin main
echo.
echo Reinstalando tarefa agendada...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_agendamento.ps1"
rmdir /s /q "%~dp0_novo"
echo.
echo Pronto. Agora rodando a primeira atualizacao (conserta o site)...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_agent.ps1"
echo Codigo: %ERRORLEVEL%
pause
