@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Lancer.ps1"
if errorlevel 1 pause
