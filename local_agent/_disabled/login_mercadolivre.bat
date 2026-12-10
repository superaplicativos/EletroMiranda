@echo off
cd /d "%~dp0\.."
set PY=python
if exist "%~dp0python_path.txt" set /p PY=<"%~dp0python_path.txt"
echo Abrindo o Chrome do agente. Faca login no Mercado Livre e depois pressione ENTER aqui.
"%PY%" "%~dp0agent_ml.py" --setup
pause
