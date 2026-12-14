# 一键接入 DeepSeek：写入 backend/.env 并校验，不改动任何代码。
# 用法：
#   1) 双击 配置DeepSeek.bat
#   2) 或命令行： powershell -ExecutionPolicy Bypass -File configure-deepseek.ps1 -ApiKey sk-xxxx
param(
    [string]$ApiKey,
    [string]$Model = "deepseek-v4-flash",
    [string]$BaseUrl = "https://api.deepseek.com",
    [int]$BackendPort = 8020
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$envPath = Join-Path $backend ".env"

if (-not (Test-Path $backend)) {
    Write-Host "[X] 找不到 backend 目录：$backend" -ForegroundColor Red
    exit 1
}

if (-not $ApiKey) {
    Write-Host ""
    Write-Host "请粘贴 DeepSeek API Key（形如 sk-xxxxxxxx，输入后回车，不显示内容）：" -ForegroundColor Cyan
    $secure = Read-Host -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $ApiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

$ApiKey = ($ApiKey -as [string]).Trim()
if ($ApiKey.Length -lt 20) {
    Write-Host "[X] Key 太短（$($ApiKey.Length) 字符），请检查是否粘贴完整。" -ForegroundColor Red
    exit 1
}

if ($ApiKey -notlike "sk-*") {
    Write-Host "[!] 提示：DeepSeek 的 Key 通常以 sk- 开头，请确认没有复制错。" -ForegroundColor Yellow
}

# 保留原有其他配置，只覆盖 DeepSeek 相关项
$lines = @()
if (Test-Path $envPath) {
    $lines = Get-Content $envPath -Encoding UTF8 | Where-Object {
        $_ -notmatch '^\s*DEEPSEEK_(ENABLED|API_KEY|MODEL|BASE_URL)\s*='
    }
} else {
    $lines = @("# 本机配置，不要提交到版本库、不要打包进交付材料")
}
$lines += "DEEPSEEK_ENABLED=true"
$lines += "DEEPSEEK_API_KEY=$ApiKey"
$lines += "DEEPSEEK_MODEL=$Model"
$lines += "DEEPSEEK_BASE_URL=$BaseUrl"
if (-not ($lines -match '^\s*OPEN_QUERY_BUDGET_SECONDS\s*=')) {
    $lines += "OPEN_QUERY_BUDGET_SECONDS=25"
}

$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($envPath, ($lines -join "`r`n") + "`r`n", $utf8)
Write-Host "[OK] 已写入 $envPath" -ForegroundColor Green
Write-Host "     Key: $($ApiKey.Substring(0,6))…（共 $($ApiKey.Length) 字符，未输出全文）"

Write-Host ""
Write-Host "正在检查后端是否在运行……" -ForegroundColor Cyan
$status = $null
try {
    $resp = Invoke-WebRequest "http://127.0.0.1:$BackendPort/api/model-status" -UseBasicParsing -TimeoutSec 5
    $status = $resp.Content | ConvertFrom-Json
} catch {
    Write-Host "[!] 后端当前没有运行（端口 $BackendPort）。" -ForegroundColor Yellow
    Write-Host "    请运行 启动DataPilot.bat，或手动执行：" -ForegroundColor Yellow
    Write-Host "    backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $BackendPort" -ForegroundColor Yellow
    Write-Host "    启动后访问 http://127.0.0.1:$BackendPort/api/model-status 应看到 ready:true" -ForegroundColor Yellow
    exit 0
}

if ($status.enabled -and $status.ready) {
    Write-Host "[OK] 模型已就绪：ready=$($status.ready) model=$($status.model)" -ForegroundColor Green
    Write-Host "     如果刚才是旧进程，请先停止再重新运行 启动DataPilot.bat 让它读到新配置。" -ForegroundColor Yellow
} else {
    Write-Host "[!] 后端在运行但尚未读到新配置（enabled=$($status.enabled) ready=$($status.ready)）。" -ForegroundColor Yellow
    Write-Host "     请停止后端后重新运行 启动DataPilot.bat。" -ForegroundColor Yellow
}