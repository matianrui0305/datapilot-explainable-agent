# ============================================================
# DataPilot first-run setup (English output: safe in any console)
#   1. create backend/.venv with Python 3.10+
#   2. pip install -r backend/requirements.txt
#   3. build frontend only when dist is missing and npm exists
# ============================================================
$ErrorActionPreference = "Continue"
$ProjectRoot = $PSScriptRoot
$Backend = Join-Path $ProjectRoot "backend"
$Frontend = Join-Path $ProjectRoot "frontend"
$VenvPython = Join-Path $Backend ".venv\Scripts\python.exe"
$DistIndex = Join-Path $Frontend "dist\index.html"
$Requirements = Join-Path $Backend "requirements.txt"

function Write-Step([string]$text) { Write-Host "[setup] $text" -ForegroundColor Cyan }

# ---------- 1. Python ----------
$PythonExe = $null
if (Test-Path -LiteralPath $VenvPython) {
    & $VenvPython -c "import sys" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $PythonExe = $VenvPython }
}

if (-not $PythonExe) {
    $Launcher = $null
    $LauncherArgs = @()
    foreach ($candidate in @("py", "python", "python3")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        $probeSets = if ($candidate -eq "py") {
            @(@("-3.12"), @("-3.11"), @("-3"))
        } else {
            @(@())
        }
        foreach ($prefix in $probeSets) {
            $probe = & $cmd.Source @prefix -c "import sys; print(sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe) {
                $Launcher = $cmd.Source
                $LauncherArgs = $prefix
                break
            }
        }
        if ($Launcher) { break }
    }
    if (-not $Launcher) {
        Write-Host "[setup] Python 3.10+ was not found." -ForegroundColor Red
        Write-Host "        Install Python 3.12 from https://www.python.org/downloads/windows/" -ForegroundColor Yellow
        Write-Host "        Tick 'Add python.exe to PATH' during installation, then run this file again." -ForegroundColor Yellow
        exit 1
    }

    Write-Step "Creating Python virtual environment (backend/.venv)"
    $venvPath = Join-Path $Backend ".venv"
    if (Test-Path -LiteralPath $venvPath) {
        Remove-Item -LiteralPath $venvPath -Recurse -Force -ErrorAction SilentlyContinue
    }
    & $Launcher @LauncherArgs -m venv $venvPath
    if (-not (Test-Path -LiteralPath $VenvPython)) {
        Write-Host "[setup] Failed to create the virtual environment." -ForegroundColor Red
        exit 1
    }
    $PythonExe = $VenvPython
}

# ---------- 2. Backend dependencies ----------
$hasDeps = $false
& $PythonExe -c "import fastapi, uvicorn, sqlalchemy, pydantic" 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) { $hasDeps = $true }

if (-not $hasDeps) {
    Write-Step "Installing backend dependencies (first run only, may take 2-5 minutes)"
    & $PythonExe -m pip install --upgrade pip --disable-pip-version-check -q
    & $PythonExe -m pip install -r $Requirements --disable-pip-version-check `
        -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[setup] Mirror failed, retrying with the default index..." -ForegroundColor Yellow
        & $PythonExe -m pip install -r $Requirements --disable-pip-version-check
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[setup] Dependency installation failed. Check the network and retry." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Step "Backend dependencies already installed"
}

# ---------- 3. Frontend ----------
if (Test-Path -LiteralPath $DistIndex) {
    Write-Step "Bundled frontend build found (Node.js not required)"
} else {
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if (-not $npm) {
        Write-Host "[setup] frontend/dist is missing and npm was not found." -ForegroundColor Red
        Write-Host "        Install Node.js 20+ and rerun, or restore the bundled dist folder." -ForegroundColor Yellow
        exit 1
    }
    Write-Step "Building frontend"
    Push-Location $Frontend
    try {
        & $npm.Source install --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $npm.Source run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally { Pop-Location }
}

Write-Step "Setup complete."
exit 0
