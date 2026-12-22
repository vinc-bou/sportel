@echo off
setlocal
echo SPORTEL - coach IA gratuit et prive (facultatif)
echo Ollama et le modele adapte a ce PC prennent 3 a 6 Go sur le disque.
choice /m "Installer le coach IA"
if errorlevel 2 exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Installer-IA.ps1"
if errorlevel 1 echo Installation non terminee. Ouvre Ollama puis relance ce fichier.
pause
