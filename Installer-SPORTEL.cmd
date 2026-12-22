@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Installer.ps1"
if errorlevel 1 (
  echo L'installation n'a pas pu se terminer.
  pause
  exit /b 1
)
echo SPORTEL est lance dans le navigateur.
pause
