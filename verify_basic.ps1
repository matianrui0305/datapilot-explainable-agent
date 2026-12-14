$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $ProjectRoot 'backend'
$Frontend = Join-Path $ProjectRoot 'frontend'
$Python = Join-Path $Backend '.venv\Scripts\python.exe'
$NpmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $Python)) { throw '请先运行 .\setup.ps1 安装依赖。' }
if (-not $NpmCommand) { throw '需要 Node.js 20+；安装后请重新打开 PowerShell。' }
$SavedModel = $env:DEEPSEEK_ENABLED
$SavedEmbedding = $env:DENSE_EMBEDDING_ENABLED
try {
    $env:DEEPSEEK_ENABLED = 'false'
    $env:DENSE_EMBEDDING_ENABLED = 'false'
    Push-Location $Backend
    try {
        Write-Host '[1/4] 基础接口、单表、文档隔离、引用与模型回退检查'
        & $Python -m pytest tests/test_basic_acceptance.py tests/test_api.py tests/test_rag.py tests/test_grounded_contract.py -q -p no:cacheprovider
        if ($LASTEXITCODE) { throw '基础自动测试失败。' }
        Write-Host '[2/4] 单表10题、限定文档10题及原有回归用例（ASGI HTTP）'
        & $Python evaluate.py
        if ($LASTEXITCODE) { throw '固定案例验收失败，请检查 outputs/evaluation.json。' }
    } finally { Pop-Location }
    Push-Location $Frontend
    try {
        Write-Host '[3/4] 前端引用高亮检查'
        & $NpmCommand.Source test
        if ($LASTEXITCODE) { throw '前端自动测试失败。' }
        Write-Host '[4/4] 前端生产构建'
        & $NpmCommand.Source run build
        if ($LASTEXITCODE) { throw '前端构建失败。' }
    } finally { Pop-Location }
    Write-Host '基础自动验收通过。最后请按 docs/BASIC_ACCEPTANCE.md 完成浏览器和新电脑检查。'
    Write-Host '这里的HTTP使用ASGI测试客户端，不代替独立部署或浏览器验收。未调用收费模型。'
} finally {
    [Environment]::SetEnvironmentVariable('DEEPSEEK_ENABLED', $SavedModel, 'Process')
    [Environment]::SetEnvironmentVariable('DENSE_EMBEDDING_ENABLED', $SavedEmbedding, 'Process')
}
