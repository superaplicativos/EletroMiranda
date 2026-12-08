@echo off
echo Disparando a tarefa agendada EletroMirandaAgenteDiario agora...
powershell.exe -NoProfile -Command "Start-ScheduledTask -TaskName EletroMirandaAgenteDiario; Start-Sleep 5; while ((Get-ScheduledTask -TaskName EletroMirandaAgenteDiario).State -eq 'Running') { Start-Sleep 10 }; Get-ScheduledTaskInfo -TaskName EletroMirandaAgenteDiario | Format-List LastRunTime,LastTaskResult,NextRunTime"
pause
