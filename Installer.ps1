$ErrorActionPreference = 'Stop'
$sportelRoot = Join-Path $env:LOCALAPPDATA 'SPORTEL'
$appDir = Join-Path $sportelRoot 'app'
$venv = Join-Path $sportelRoot 'env'
$python = Join-Path $venv 'Scripts\python.exe'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$legacyDir = Join-Path $env:LOCALAPPDATA 'Coach42'
$startupDir = [Environment]::GetFolderPath('Startup')
$legacyShortcut = Join-Path $startupDir 'Coach42.lnk'
$startupShortcut = Join-Path $startupDir 'SPORTEL.lnk'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) 'SPORTEL.lnk'
$legacyBackup = Join-Path $sportelRoot 'ancien-Coach42'
$dataDir = Join-Path $sportelRoot 'data'
$profile = Join-Path $dataDir 'profiles\legacy'

New-Item -ItemType Directory -Path $appDir,$dataDir -Force | Out-Null
if (!(Test-Path -LiteralPath $python)) {
    $hasPython = $false
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 --version; $hasPython = $LASTEXITCODE -eq 0 }
    if (!$hasPython) {
        if (!(Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Python 3.12 ou winget est requis.' }
        & winget install -e --id Python.Python.3.12 --scope user
    }
    $userPython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (Test-Path -LiteralPath $userPython) { & $userPython -m venv $venv }
    else { & py -3.12 -m venv $venv }
    if ($LASTEXITCODE -ne 0) { throw 'Creation de Python SPORTEL impossible.' }
}
& $python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt') --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw 'Installation des dependances impossible.' }

# Only the old automatic worker belonging to this Windows installation is retired.
$legacyExe = Join-Path $legacyDir 'env\Scripts\pythonw.exe'
$processes = @(Get-CimInstance Win32_Process)
$legacyWorkers = @($processes | Where-Object { $_.ExecutablePath -eq $legacyExe -and $_.CommandLine -match 'coach\.py\s+--auto' })
$childWorkers = @($processes | Where-Object { $_.ParentProcessId -in $legacyWorkers.ProcessId -and $_.Name -eq 'pythonw.exe' -and $_.CommandLine -match 'coach\.py\s+--auto' })
$newlyMigrated = $false
$accountDb = Join-Path $dataDir 'accounts.sqlite3'
$accountCount = 0
if (Test-Path -LiteralPath $accountDb) {
    $accountCount = & $python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print(c.execute('SELECT COUNT(*) FROM accounts').fetchone()[0]); c.close()" $accountDb
    if ($LASTEXITCODE -ne 0) { throw 'Impossible de verifier les comptes SPORTEL.' }
}
if ((Test-Path -LiteralPath (Join-Path $legacyDir 'journal.bin')) -and ($accountCount -eq 0) -and (!(Test-Path -LiteralPath (Join-Path $profile 'journal.bin')) -or (Test-Path -LiteralPath $legacyShortcut))) {
    New-Item -ItemType Directory -Path $legacyBackup,$profile -Force | Out-Null
    $snapshot = Join-Path $legacyBackup ('migration-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    New-Item -ItemType Directory -Path $snapshot -Force | Out-Null
    foreach ($name in @('journal.bin','session.bin','coach.py','Bilan.html','Etat.txt')) {
        $source = Join-Path $legacyDir $name
        if (Test-Path -LiteralPath $source) { Copy-Item -LiteralPath $source -Destination $snapshot -ErrorAction Stop }
    }
    & $python (Join-Path $PSScriptRoot 'migration.py') $snapshot $profile
    if ($LASTEXITCODE -ne 0) { throw 'Migration du journal non conforme.' }
    $newlyMigrated = $true
}

# Replacing program files never touches the account database or athlete profiles.
$sportelWorkers = @($processes | Where-Object { $_.ExecutablePath -eq $pythonw -and $_.CommandLine -match 'app\.py' })
$sportelChildren = @($processes | Where-Object { $_.ParentProcessId -in $sportelWorkers.ProcessId -and $_.Name -eq 'pythonw.exe' -and $_.CommandLine -match 'app\.py' })
foreach ($worker in ($sportelChildren + $sportelWorkers)) { Stop-Process -Id $worker.ProcessId -ErrorAction SilentlyContinue }
foreach ($name in @('app.py','core.py','outdoors.py','garmin_service.py','Lancer.ps1','Lancer-SPORTEL.cmd','Lancer.pyw','requirements.txt','templates','static')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $appDir -Recurse -Force
}
try {
    if ($newlyMigrated) { foreach ($worker in ($childWorkers + $legacyWorkers)) { Stop-Process -Id $worker.ProcessId -ErrorAction SilentlyContinue } }
    Start-Process -FilePath $pythonw -ArgumentList 'app.py' -WorkingDirectory $appDir -WindowStyle Hidden
    $healthy = $false
    for ($i=0; $i -lt 40 -and !$healthy; $i++) {
        try { $healthy = (Invoke-RestMethod -Uri 'http://127.0.0.1:18742/health' -TimeoutSec 2).name -eq 'SPORTEL' } catch { Start-Sleep -Milliseconds 250 }
    }
    if (!$healthy) { throw 'Le serveur SPORTEL ne repond pas.' }
    if ($newlyMigrated -and (Test-Path -LiteralPath $legacyShortcut)) { Move-Item -LiteralPath $legacyShortcut -Destination (Join-Path $legacyBackup 'Coach42.lnk') -Force }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($startupShortcut)
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = 'app.py'
    $shortcut.WorkingDirectory = $appDir
    $shortcut.Save()
    $shortcut = $shell.CreateShortcut($desktopShortcut)
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = '"' + (Join-Path $appDir 'Lancer.pyw') + '"'
    $shortcut.WorkingDirectory = $appDir
    $shortcut.IconLocation = (Join-Path $appDir 'static\sportel.ico') + ',0'
    $shortcut.Description = 'Ouvrir SPORTEL, ton coach de course'
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    Start-Process 'http://127.0.0.1:18742/'
} catch {
    if ($newlyMigrated -and (Test-Path -LiteralPath $legacyExe)) { Start-Process -FilePath $legacyExe -ArgumentList 'coach.py','--auto' -WorkingDirectory $legacyDir -WindowStyle Hidden }
    throw
}
Write-Host 'SPORTEL v2.0 installe. Cree ton identifiant et ton mot de passe dans le navigateur.'
if (!$env:SPORTEL_NO_AI_PROMPT) {
    Write-Host ''
    Write-Host 'Coach IA gratuit et prive (facultatif) : il explique ton programme et te conseille.'
    Write-Host 'Il fonctionne sur ce PC, sans Internet pour tes donnees, et prend 3 a 6 Go.'
    $answer = Read-Host 'Installer le coach IA maintenant ? (O/N)'
    if ($answer -match '^[oOyY]') {
        try { & (Join-Path $PSScriptRoot 'Installer-IA.ps1') }
        catch { Write-Host ('Coach IA non installe : ' + $_.Exception.Message + ' Tu pourras relancer Installer-IA.cmd plus tard.') }
    } else { Write-Host 'Tu pourras l''installer plus tard avec Installer-IA.cmd.' }
}
