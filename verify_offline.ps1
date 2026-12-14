$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendRoot = Join-Path $ProjectRoot 'backend'
$TaskPython = Join-Path $BackendRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $TaskPython)) { throw '请先运行 setup.ps1 创建后端环境。' }
$env:DEEPSEEK_ENABLED = 'false'
$env:DENSE_EMBEDDING_ENABLED = 'false'
Push-Location $BackendRoot
try {
    Write-Host '离线处理链回归：不验证 HTTP、CORS、线上模型或真实并发。'
    & $TaskPython run_offline_tests.py
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $TaskPython evaluate.py --transport direct
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $TaskPython evaluate_schema.py
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Write-Host '离线检查通过；完整网络验收请在本机运行 verify.ps1。'
}
finally { Pop-Location }
