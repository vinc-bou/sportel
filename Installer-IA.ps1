# Optional free local AI coach: installs Ollama and the model that fits this PC.
$ErrorActionPreference = 'Stop'
$ollama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
$api = 'http://127.0.0.1:11434/api/version'

function Test-Ollama { try { [bool](Invoke-RestMethod -Uri $api -TimeoutSec 2).version } catch { $false } }

function Get-CoachModel {
    # 8B needs a graphics card with 8 GB or about 16 GB of memory; otherwise the 3B model.
    $ramGb = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
    $vramGb = 0
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($smi) {
        $mb = & $smi.Source --query-gpu=memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1
        if ($mb -match '^\s*\d+') { $vramGb = [int]$mb / 1024 }
    }
    if ($vramGb -ge 7.5 -or $ramGb -ge 15) { 'ministral-3:8b' } else { 'ministral-3:3b' }
}

if (!(Test-Path -LiteralPath $ollama) -and !(Get-Command ollama -ErrorAction SilentlyContinue)) {
    if (!(Get-Command winget -ErrorAction SilentlyContinue)) { throw 'winget est requis pour installer Ollama (ou installe Ollama depuis ollama.com).' }
    & winget install -e --id Ollama.Ollama --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw 'Installation d''Ollama impossible.' }
}
if (!(Test-Path -LiteralPath $ollama)) { $ollama = (Get-Command ollama).Source }
if (!(Test-Ollama)) {
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
    for ($i = 0; $i -lt 40 -and !(Test-Ollama); $i++) { Start-Sleep -Milliseconds 500 }
    if (!(Test-Ollama)) { throw 'Ollama ne demarre pas. Ouvre l''application Ollama puis relance Installer-IA.cmd.' }
}
$model = Get-CoachModel
Write-Host "Telechargement du coach IA ($model). Cela peut prendre plusieurs minutes..."
& $ollama pull $model
if ($LASTEXITCODE -ne 0) { throw "Telechargement du modele $model impossible." }
Write-Host "Coach IA pret : $model. SPORTEL l'utilisera automatiquement."
