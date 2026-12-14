@echo off
rem ============================================================
rem  DataPilot V1.0 - start services only
rem  Use this after the first successful run of 一键启动DataPilot.bat
rem  Backend 8020 / Frontend 5175 / browser opens automatically
rem ============================================================
setlocal
cd /d "%~dp0"

echo.
echo Starting DataPilot (backend 8020 + frontend 5175)...
echo.

if not exist "backend\.venv\Scripts\python.exe" (
  echo [ERROR] Python environment not found.
  echo         Please run 一键启动DataPilot.bat first.
  pause
  exit /b 1
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-datapilot.ps1"
if errorlevel 1 (
  echo.
  echo [ERROR] Startup failed. Read the messages above.
  pause
  exit /b 1
)
exit /b 0
