$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA 'SPORTEL\env\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Installe SPORTEL avant de construire son installateur.' }
$files = @(
    'Installer.ps1', 'Installer-IA.ps1', 'Installer-IA.cmd',
    'Lancer.ps1', 'Lancer-SPORTEL.cmd', 'Lancer.pyw',
    'requirements.txt', 'app.py', 'core.py', 'outdoors.py',
    'garmin_service.py', 'migration.py', 'templates', 'static', 'Lisez-moi.txt'
)
$payload = Join-Path $env:TEMP 'SPORTEL-payload.zip'
$dist = Join-Path $env:TEMP 'sportel-exe-dist'
$build = Join-Path $env:TEMP 'sportel-exe-build'
Compress-Archive -LiteralPath ($files | ForEach-Object { Join-Path $root $_ }) -DestinationPath $payload -Force
& $python -m pip install 'pyinstaller==6.17.0' --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw 'Installation de PyInstaller impossible.' }
& $python -m PyInstaller --clean --noconfirm --onefile --console `
    --name SPORTEL-Installer --icon (Join-Path $root 'static\sportel.ico') `
    --add-data "$payload;." --distpath $dist --workpath $build --specpath $build `
    (Join-Path $root 'installer_exe.py')
if ($LASTEXITCODE -ne 0) { throw 'Construction de l installateur impossible.' }
Write-Host (Join-Path $dist 'SPORTEL-Installer.exe')
