$ErrorActionPreference = 'Stop'
$sportelRoot = Join-Path $env:LOCALAPPDATA 'SPORTEL'
$python = Join-Path $sportelRoot 'env\Scripts\pythonw.exe'
$appDir = Join-Path $sportelRoot 'app'
$url = 'http://127.0.0.1:18742/'
function Test-Sportel {
    try { (Invoke-RestMethod -Uri ($url+'health') -TimeoutSec 2).name -eq 'SPORTEL' } catch { $false }
}
if (!(Test-Sportel)) {
    Start-Process -FilePath $python -ArgumentList 'app.py' -WorkingDirectory $appDir -WindowStyle Hidden
    for ($i = 0; $i -lt 40 -and !(Test-Sportel); $i++) { Start-Sleep -Milliseconds 250 }
    if (!(Test-Sportel)) { throw 'SPORTEL ne repond pas sur le port local 18742.' }
}
Start-Process $url
