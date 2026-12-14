param(
    [switch]$Restart,
    [switch]$NoBrowser,
    [switch]$ExitAfterReady
)

$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
$Backend = Join-Path $ProjectRoot "backend"
$Frontend = Join-Path $ProjectRoot "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$RuntimeDirectory = Join-Path $ProjectRoot ".runtime"
$NpmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
$Npm = if ($NpmCommand) { $NpmCommand.Source } else { $null }

function Test-PortAvailable([int]$Port) {
    $Listener = $null
    try {
        $Listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
        $Listener.Start()
        return $true
    }
    catch { return $false }
    finally { if ($null -ne $Listener) { $Listener.Stop() } }
}

function Find-FreePort([int]$StartPort) {
    for ($Port = $StartPort; $Port -lt ($StartPort + 100); $Port++) {
        if (Test-PortAvailable $Port) { return $Port }
    }
    throw "No free local port was found near $StartPort."
}

function Test-HttpReady([string]$Url) {
    try {
        $Response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
        return $Response.StatusCode -ge 200 -and $Response.StatusCode -lt 500
    }
    catch { return $false }
}

if (-not (Test-Path $Python)) { throw "Python environment is missing. Run setup.ps1 first." }
& $Python -c "import fastapi, uvicorn, sqlalchemy" 2>$null
if ($LASTEXITCODE -ne 0) { throw "Python environment or dependencies are invalid. Run setup.ps1 again." }
if (-not $Npm) { throw "npm was not found. Install Node.js 20+, reopen PowerShell, and try again." }
if (-not (Test-Path (Join-Path $Frontend "node_modules\vite\bin\vite.js"))) {
    throw "Frontend dependencies are missing. Run setup.ps1 again."
}

New-Item -ItemType Directory -Path $RuntimeDirectory -Force | Out-Null
$BackendPort = Find-FreePort 8020
$FrontendPort = Find-FreePort 5175
if ($FrontendPort -eq $BackendPort) { $FrontendPort = Find-FreePort ($FrontendPort + 1) }

$BackendLog = Join-Path $RuntimeDirectory "backend.log"
$FrontendLog = Join-Path $RuntimeDirectory "frontend.log"
$BackendErrorLog = Join-Path $RuntimeDirectory "backend-error.log"
$FrontendErrorLog = Join-Path $RuntimeDirectory "frontend-error.log"
Remove-Item -LiteralPath $BackendLog, $FrontendLog, $BackendErrorLog, $FrontendErrorLog -Force -ErrorAction SilentlyContinue

$FrontendOrigin = "http://127.0.0.1:$FrontendPort"
$env:CORS_ORIGINS = "$FrontendOrigin,http://localhost:$FrontendPort"
$BackendProcess = Start-Process -FilePath $Python -ArgumentList @(
    "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$BackendPort"
) -WorkingDirectory $Backend -RedirectStandardOutput $BackendLog -RedirectStandardError $BackendErrorLog -WindowStyle Hidden -PassThru

$env:VITE_BACKEND_TARGET = "http://127.0.0.1:$BackendPort"
$env:VITE_API_BASE_URL = ""
$FrontendProcess = Start-Process -FilePath $Npm -ArgumentList @(
    "run", "dev", "--", "--host", "127.0.0.1", "--port", "$FrontendPort", "--strictPort"
) -WorkingDirectory $Frontend -RedirectStandardOutput $FrontendLog -RedirectStandardError $FrontendErrorLog -WindowStyle Hidden -PassThru

@{
    backend_pid = $BackendProcess.Id
    frontend_pid = $FrontendProcess.Id
    backend_port = $BackendPort
    frontend_port = $FrontendPort
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $RuntimeDirectory "services.json") -Encoding UTF8

Write-Host "Waiting for DataPilot services..."
$Ready = $false
for ($Attempt = 1; $Attempt -le 60; $Attempt++) {
    if ($BackendProcess.HasExited -or $FrontendProcess.HasExited) { break }
    if ((Test-HttpReady "http://127.0.0.1:$BackendPort/health") -and (Test-HttpReady "http://127.0.0.1:$FrontendPort/")) {
        $Ready = $true
        break
    }
    Start-Sleep -Seconds 1
    $BackendProcess.Refresh()
    $FrontendProcess.Refresh()
}

if (-not $Ready) {
    Write-Host "Backend log: $BackendErrorLog"
    Write-Host "Frontend log: $FrontendErrorLog"
    if (Test-Path $BackendErrorLog) { Get-Content -LiteralPath $BackendErrorLog -Tail 20 }
    if (Test-Path $FrontendErrorLog) { Get-Content -LiteralPath $FrontendErrorLog -Tail 20 }
    throw "DataPilot failed to start. The error logs are shown above."
}

$Url = "http://127.0.0.1:$FrontendPort/"
Write-Host "DataPilot is ready: $Url"
if (-not $NoBrowser) { Start-Process $Url }

if ($ExitAfterReady) {
    foreach ($ServiceProcess in @($BackendProcess, $FrontendProcess)) {
        if ($null -ne $ServiceProcess -and -not $ServiceProcess.HasExited) {
            Stop-Process -Id $ServiceProcess.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item -LiteralPath (Join-Path $RuntimeDirectory "services.json") -Force -ErrorAction SilentlyContinue
    exit 0
}

Write-Host ""
Write-Host "Keep this window open while using DataPilot."
Write-Host "Press Ctrl+C here when you want to stop both services."
try {
    while ($true) {
        Start-Sleep -Seconds 3
        $BackendProcess.Refresh()
        $FrontendProcess.Refresh()
        if ($BackendProcess.HasExited) {
            throw "The backend stopped unexpectedly. See $BackendErrorLog"
        }
        if ($FrontendProcess.HasExited) {
            throw "The frontend stopped unexpectedly. See $FrontendErrorLog"
        }
    }
}
finally {
    foreach ($ServiceProcess in @($BackendProcess, $FrontendProcess)) {
        if ($null -ne $ServiceProcess -and -not $ServiceProcess.HasExited) {
            Stop-Process -Id $ServiceProcess.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item -LiteralPath (Join-Path $RuntimeDirectory "services.json") -Force -ErrorAction SilentlyContinue
}
