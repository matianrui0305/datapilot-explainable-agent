@echo off
rem ============================================================
rem  DataPilot V1.0 - one click start
rem  First run: create venv + install backend dependencies
rem  Then: start backend (8020) + frontend (5175) + open browser
rem  ASCII only on purpose: works with any Windows code page.
rem ============================================================
setlocal
cd /d "%~dp0"

echo.
echo ============================================
echo   DataPilot V1.0  -  one click start
echo ============================================
echo.

if not exist "backend\.venv\Scripts\python.exe" goto :setup
"backend\.venv\Scripts\python.exe" -c "import fastapi, uvicorn, sqlalchemy" >nul 2>&1
if errorlevel 1 goto :setup
goto :start

:setup
echo [1/2] First run: preparing Python environment...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
if errorlevel 1 (
  echo.
  echo [ERROR] Environment setup failed. Read the messages above.
  echo         Typical causes: Python 3.10+ not installed, or no network.
  pause
  exit /b 1
)

:start
echo [2/2] Starting DataPilot...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-datapilot.ps1"
if errorlevel 1 (
  echo.
  echo [ERROR] Startup failed. Read the messages above.
  pause
  exit /b 1
)
exit /b 0
