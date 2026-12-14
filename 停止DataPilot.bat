@echo off
rem Stop DataPilot services started by start-datapilot.ps1
setlocal
cd /d "%~dp0"
echo Stopping DataPilot...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-datapilot.ps1"
echo.
echo Done.
timeout /t 2 >nul
exit /b 0
