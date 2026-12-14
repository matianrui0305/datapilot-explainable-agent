# ============================================================
# DataPilot 一键启动
# 启动后端(8020) + 前端(5175) + 自动打开浏览器
# ============================================================

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$Root        = $PSScriptRoot
$BackendDir  = Join-Path $Root 'backend'
$DistDir     = Join-Path $Root 'frontend\dist'
$Python      = Join-Path $BackendDir '.venv\Scripts\python.exe'
$RunDir      = Join-Path $Root '.run'
$BackendPort = 8020
$FrontendPort = 5175
$Url         = "http://localhost:$FrontendPort"

function Test-PortOpen([int]$port) {
    return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

function Wait-HttpOk([string]$url, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $url -TimeoutSec 3 -UseBasicParsing
            if ($r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 600
    }
    return $false
}

Write-Host ''
Write-Host '========================================' -ForegroundColor Cyan
Write-Host '        DataPilot 启动中...' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ''

# ---------- 前置检查 ----------
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host '[错误] 找不到 Python 环境：' -ForegroundColor Red
    Write-Host "       $Python" -ForegroundColor Red
    Write-Host ''
    Write-Host '原因：项目目录被移动，或还没装依赖。' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '解决：先双击根目录的「一键启动DataPilot.bat」（会自动执行 setup.ps1 安装依赖）。' -ForegroundColor Yellow
    exit 1
}
if (-not (Test-Path -LiteralPath (Join-Path $DistDir 'index.html'))) {
    Write-Host '[错误] 找不到前端构建产物：' -ForegroundColor Red
    Write-Host "       $DistDir\index.html" -ForegroundColor Red
    Write-Host ''
    Write-Host '原因：前端还没构建。请在 frontend 目录运行 npm install 和 npm run build。' -ForegroundColor Yellow
    exit 1
}

New-Item -ItemType Directory -Force -Path $RunDir | Out-Null

# ---------- 启动后端 ----------
# 端口被占时不能盲目跳过：可能是别的副本（例如旧的 v5）在跑，
# 那样界面看着正常，实际用的却是另一份代码（表现为"某几个问题特别慢"）。
$expectVersion = if (Test-Path (Join-Path $Root 'VERSION')) { (Get-Content (Join-Path $Root 'VERSION') -Raw).Trim() } else { '' }
function Get-RunningBackendVersion {
    try {
        $spec = Invoke-WebRequest "http://127.0.0.1:$BackendPort/openapi.json" -UseBasicParsing -TimeoutSec 5
        return ($spec.Content | ConvertFrom-Json).info.version
    } catch { return $null }
}

if (Test-PortOpen $BackendPort) {
    $running = Get-RunningBackendVersion
    if ($expectVersion -and $running -and $running -ne $expectVersion) {
        Write-Host "[1/3] 检测到端口 $BackendPort 上是另一个版本（$running ≠ $expectVersion），先停掉它…" -ForegroundColor DarkYellow
        $stale = Get-NetTCPConnection -LocalPort $BackendPort -State Listen -ErrorAction SilentlyContinue
        foreach ($staleProcessId in ($stale | Select-Object -ExpandProperty OwningProcess -Unique)) {
            Stop-Process -Id $staleProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Seconds 2
        Write-Host "[1/3] 正在启动后端（端口 $BackendPort，版本 $expectVersion）..." -ForegroundColor Green
        $proc = Start-Process -FilePath $Python `
            -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$BackendPort" `
            -WorkingDirectory $BackendDir -WindowStyle Minimized -PassThru
        Set-Content -LiteralPath (Join-Path $RunDir 'backend.pid') -Value $proc.Id -Encoding ascii
        if (-not (Wait-HttpOk "http://127.0.0.1:$BackendPort/health" 60)) {
            Write-Host '      后端启动超时 ❌' -ForegroundColor Red
            exit 1
        }
        Write-Host '      后端就绪 ✅' -ForegroundColor Green
    } else {
        Write-Host "[1/3] 后端已在运行（端口 $BackendPort，版本 $running），跳过启动" -ForegroundColor DarkYellow
    }
} else {
    Write-Host "[1/3] 正在启动后端（端口 $BackendPort）..." -ForegroundColor Green
    $proc = Start-Process -FilePath $Python `
        -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$BackendPort" `
        -WorkingDirectory $BackendDir -WindowStyle Minimized -PassThru
    Set-Content -LiteralPath (Join-Path $RunDir 'backend.pid') -Value $proc.Id -Encoding ascii

    if (Wait-HttpOk "http://127.0.0.1:$BackendPort/health" 60) {
        Write-Host '      后端就绪 ✅' -ForegroundColor Green
    } else {
        Write-Host '      后端启动超时 ❌' -ForegroundColor Red
        Write-Host '      请检查是否缺少依赖，或端口被占用。' -ForegroundColor Yellow
        exit 1
    }
}

# ---------- 启动前端 ----------
if (Test-PortOpen $FrontendPort) {
    Write-Host "[2/3] 前端已在运行（端口 $FrontendPort），跳过启动" -ForegroundColor DarkYellow
} else {
    Write-Host "[2/3] 正在启动前端（端口 $FrontendPort）..." -ForegroundColor Green
    # 用 serve.py 而不是 python -m http.server：
    #   index.html 发 no-store，避免浏览器拿旧页面；assets 带哈希可长期缓存
    $ServeScript = Join-Path $Root 'serve.py'
    if (Test-Path -LiteralPath $ServeScript) {
        $proc = Start-Process -FilePath $Python `
            -ArgumentList "`"$ServeScript`"", "$FrontendPort", "$DistDir", "127.0.0.1:$BackendPort" `
            -WorkingDirectory $Root -WindowStyle Minimized -PassThru
    } else {
        $proc = Start-Process -FilePath $Python `
            -ArgumentList '-m', 'http.server', "$FrontendPort", '--bind', '127.0.0.1' `
            -WorkingDirectory $DistDir -WindowStyle Minimized -PassThru
    }
    Set-Content -LiteralPath (Join-Path $RunDir 'frontend.pid') -Value $proc.Id -Encoding ascii

    if (Wait-HttpOk $Url 30) {
        Write-Host '      前端就绪 ✅' -ForegroundColor Green
    } else {
        Write-Host '      前端启动超时 ❌' -ForegroundColor Red
        exit 1
    }
}

# ---------- 检查模型 ----------
Write-Host '[3/3] 检查模型状态...' -ForegroundColor Green
try {
    $ms = Invoke-WebRequest -Uri "http://127.0.0.1:$BackendPort/api/model-status" -TimeoutSec 8 -UseBasicParsing
    $m = $ms.Content | ConvertFrom-Json
    if ($m.ready) {
        Write-Host "      模型就绪 ✅  $($m.model)" -ForegroundColor Green
    } else {
        Write-Host '      模型未启用（仍可用规则模式回答）' -ForegroundColor DarkYellow
    }
} catch {
    Write-Host '      模型状态查询失败（不影响使用）' -ForegroundColor DarkYellow
}

# ---------- 打开浏览器 ----------
Write-Host ''
Write-Host '========================================' -ForegroundColor Cyan
Write-Host '  启动成功！浏览器即将打开' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ''
Write-Host "  前端地址：$Url" -ForegroundColor White
Write-Host "  后端接口：http://127.0.0.1:$BackendPort/docs" -ForegroundColor White
Write-Host ''
Write-Host '  停止服务：双击桌面「停止DataPilot」' -ForegroundColor Gray
Write-Host '  或直接关闭任务栏里两个最小化的窗口' -ForegroundColor Gray
Write-Host ''

Start-Process $Url
exit 0
