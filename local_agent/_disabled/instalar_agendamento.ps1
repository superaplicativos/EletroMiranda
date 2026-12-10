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

Write-Host '[4/5] Publicando o codigo novo do agente no GitHub...'
$ErrorActionPreference = 'Continue'
$NewYml = Join-Path $AgentDir 'sync_novo.yml'
if (Test-Path $NewYml) {
  Copy-Item $NewYml (Join-Path $Root '.github\workflows\sync.yml') -Force
  Remove-Item $NewYml -Force
}
git rm -r -q --cached local_agent/__pycache__ 2>$null
git add .gitignore .github/workflows/sync.yml local_agent/agent_ml.py local_agent/run_agent.ps1 `
  local_agent/instalar_agendamento.ps1 local_agent/instalar_windows.bat local_agent/login_mercadolivre.bat local_agent/teste_sem_publicar.bat local_agent/rodar_agora.bat `
  local_agent/README_PC.md scripts/build_seo.py scripts/generate_daily_blog.py
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
  git commit -q -m 'Agente local reescrito: preco real, meli.la validado, publica so o verificado, agendamento robusto'
  git pull --rebase --autostash -q origin main
  git push -q origin main
  if ($LASTEXITCODE -eq 0) { Write-Host '      Codigo publicado.' } else { Write-Host '      [AVISO] push falhou, veja acima.' }
} else { Write-Host '      Nada novo para publicar.' }

Write-Host '[5/5] Pronto.'
Write-Host '  Teste agora:  Start-ScheduledTask -TaskName EletroMirandaAgenteDiario'
Write-Host '  Log:          logs\agente_<data>.log    Status: logs\ultimo_status.json'
