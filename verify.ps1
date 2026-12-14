$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
$Backend = Join-Path $ProjectRoot "backend"
$Frontend = Join-Path $ProjectRoot "frontend"
$NpmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
$Npm = if ($NpmCommand) { $NpmCommand.Source } else { $null }
# 验收固定基线不得调用真实模型或消耗用户 API；模型适配器由模拟响应单测覆盖。
$env:DEEPSEEK_ENABLED = "false"
$env:DENSE_EMBEDDING_ENABLED = "false"

$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$PythonWorks = $false
if (Test-Path $Python) {
    & $Python -c "import sys" 2>$null
    $PythonWorks = $LASTEXITCODE -eq 0
}
if (-not $PythonWorks) {
    $CodexPython = Join-Path $Backend ".venv-codex\Scripts\python.exe"
    if (Test-Path $CodexPython) { $Python = $CodexPython }
    else { throw "项目虚拟环境不可用。请先运行 .\setup.ps1。" }
}

$SitePackages = Join-Path (Split-Path -Parent (Split-Path -Parent $Python)) "Lib\site-packages"
if (Test-Path $SitePackages) { $env:PYTHONPATH = $SitePackages }

Write-Host "[1/9] 后端自动化测试"
Push-Location $Backend
try {
    $PytestTemp = Join-Path $Backend ("test-tmp-" + [guid]::NewGuid().ToString("N"))
    & $Python -m pytest tests -q -p no:cacheprovider --basetemp=$PytestTemp
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
finally { Pop-Location }

Write-Host "[2/9] 固定基线、10道单表与10道限定文档评测"
Push-Location $Backend
try { & $Python evaluate.py; if ($LASTEXITCODE) { exit $LASTEXITCODE } }
finally { Pop-Location }

Write-Host "[3/9] OCR 文本质量基线"
Push-Location $Backend
try { & $Python ocr_quality.py; if ($LASTEXITCODE) { exit $LASTEXITCODE } }
finally { Pop-Location }

Write-Host "[4/9] 数据库规模基准"
Push-Location $Backend
try { & $Python benchmark_scale.py; if ($LASTEXITCODE) { exit $LASTEXITCODE } }
finally { Pop-Location }

Write-Host "[5/9] 文档检索规模基准"
Push-Location $Backend
try { & $Python benchmark_rag_scale.py; if ($LASTEXITCODE) { exit $LASTEXITCODE } }
finally { Pop-Location }

Write-Host "[6/9] API 并发吞吐基准"
Push-Location $Backend
try { & $Python benchmark_concurrency.py; if ($LASTEXITCODE) { exit $LASTEXITCODE } }
finally { Pop-Location }

Write-Host "[7/9] Vue 生产构建"
if (-not $Npm) { throw "未找到 npm。请安装 Node.js 20+，或把 npm 加入 PATH。" }
Push-Location $Frontend
try {
    & $Npm test; if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $Npm run build; if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
finally { Pop-Location }

Write-Host "[8/9] 源码包完整性"
& $Python (Join-Path $ProjectRoot "package_submission.py")
if ($LASTEXITCODE) { exit $LASTEXITCODE }

Write-Host "[9/9] 队伍交付包完整性"
& $Python (Join-Path $ProjectRoot "package_release.py")
if ($LASTEXITCODE) { exit $LASTEXITCODE }

Write-Host "全部检查通过。"
