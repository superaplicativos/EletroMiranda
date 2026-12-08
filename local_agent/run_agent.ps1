# Executa um ciclo do agente Eletro Miranda (chamado pelo Agendador de Tarefas).
# Grava log em logs\agente_AAAA-MM-DD.log e avisa no Windows se algo falhar.

$ErrorActionPreference = 'Continue'
$AgentDir = $PSScriptRoot
$Root = Split-Path -Parent $AgentDir
Set-Location $Root

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$LogDir = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir ("agente_{0}.log" -f (Get-Date -Format 'yyyy-MM-dd'))

# Mantem so os ultimos 30 logs
Get-ChildItem $LogDir -Filter 'agente_*.log' | Sort-Object Name -Descending | Select-Object -Skip 30 | Remove-Item -Force -ErrorAction SilentlyContinue

# Python definido na instalacao (evita o atalho da Microsoft Store)
$PyFile = Join-Path $AgentDir 'python_path.txt'
if (Test-Path $PyFile) { $Py = (Get-Content $PyFile -Raw).Trim() } else { $Py = 'python' }

# Fecha Chrome/Edge que sobrou de uma execucao travada usando o perfil do agente
Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -like '*ml_profile*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2

$Agent = Join-Path $AgentDir 'agent_ml.py'
$ArgStr = ($args -join ' ')
Add-Content -Path $Log -Value ("`r`n===== inicio {0} =====" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) -Encoding UTF8
cmd.exe /s /c "`"`"$Py`" -u `"$Agent`" $ArgStr >> `"$Log`" 2>&1`""
$code = $LASTEXITCODE
Add-Content -Path $Log -Value ("===== fim {0} codigo {1} =====" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $code) -Encoding UTF8

if ($code -ne 0) {
  switch ($code) {
    2 { $msg = 'O Mercado Livre pediu login ou verificacao. Rode local_agent\login_mercadolivre.bat.' }
    3 { $msg = 'Falha ao publicar no GitHub. Veja o log em logs\.' }
    4 { $msg = 'Nenhum produto foi verificado hoje; o site nao foi atualizado. Veja o log.' }
    default { $msg = "Erro no agente (codigo $code). Veja o log em logs\." }
  }
  try {
    Add-Type -AssemblyName System.Windows.Forms
    $n = New-Object System.Windows.Forms.NotifyIcon
    $n.Icon = [System.Drawing.SystemIcons]::Warning
    $n.BalloonTipTitle = 'Eletro Miranda'
    $n.BalloonTipText = $msg
    $n.Visible = $true
    $n.ShowBalloonTip(15000)
    Start-Sleep -Seconds 16
    $n.Dispose()
  } catch { }
}
exit $code
