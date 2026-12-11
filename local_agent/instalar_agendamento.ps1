# Instalador do agente Eletro Miranda: Python, dependencias, tarefa agendada e
# publicacao inicial do codigo novo no GitHub. Pode rodar quantas vezes quiser.

$ErrorActionPreference = 'Stop'
$AgentDir = $PSScriptRoot
$Root = Split-Path -Parent $AgentDir
Set-Location $Root
$TaskName = 'EletroMirandaAgenteDiario'

function Find-Python {
  $cands = @()
  try { $e = & py -3 -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $e) { $cands += "$e".Trim() } } catch { }
  try { $e = & python -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $e) { $cands += "$e".Trim() } } catch { }
  foreach ($c in $cands) { if (($c -notlike '*WindowsApps*') -and (Test-Path $c)) { return $c } }
  return $null
}

Write-Host '[1/5] Localizando Python...'
$Py = Find-Python
if (-not $Py) { throw 'Python nao encontrado. Instale com: winget install -e --id Python.Python.3.11' }
Set-Content -Path (Join-Path $AgentDir 'python_path.txt') -Value $Py -Encoding ASCII
Write-Host "      $Py"

Write-Host '[2/5] Instalando dependencias...'
& $Py -m pip install --quiet --disable-pip-version-check -r (Join-Path $AgentDir 'requirements_local.txt')
& $Py -m playwright install chromium | Out-Null

Write-Host '[3/5] Registrando tarefa agendada (06:00 e 18:00)...'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$AgentDir\run_agent.ps1`"" `
  -WorkingDirectory $Root
$triggers = @(
  (New-ScheduledTaskTrigger -Daily -At '06:00'),
  (New-ScheduledTaskTrigger -Daily -At '18:00')
)
$principal = New-ScheduledTaskPrincipal -UserId ("{0}\{1}" -f $env:USERDOMAIN, $env:USERNAME) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings `
  -Description 'Eletro Miranda: atualiza precos reais e links meli.la e publica no GitHub' | Out-Null
Write-Host "      Tarefa $TaskName registrada."

Write-Host '[4/5] Codigo do agente publicado pelo reativar_agente.bat (nada a fazer aqui).'

Write-Host '[5/5] Pronto.'
Write-Host '  Teste agora:  Start-ScheduledTask -TaskName EletroMirandaAgenteDiario'
Write-Host '  Log:          logs\agente_<data>.log    Status: logs\ultimo_status.json'
