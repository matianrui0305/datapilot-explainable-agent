$ErrorActionPreference = "Stop"
# 录像前一键准备：清状态 -> 重启服务 -> 自检 -> 再清会话 -> 开浏览器 -> 打印提词卡
# 双击同目录 demo-prepare.bat 运行

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$backend = Join-Path $root "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$backendUrl = "http://127.0.0.1:8020"
$frontendUrl = "http://127.0.0.1:5175"

Write-Host "============================================================"
Write-Host "  DataPilot 录像前准备"
Write-Host "============================================================"

if (-not (Test-Path $python)) {
    Write-Host "[X] 找不到 python：$python" -ForegroundColor Red
    Write-Host "    请先运行 setup.ps1 安装依赖" -ForegroundColor Yellow
    exit 1
}

$conversations = Join-Path $backend "data\user\conversations.json"
$uploads = Join-Path $backend "data\uploads"

function Clear-DemoState {
    param([string]$Label)
    if (Test-Path $conversations) {
        [System.IO.File]::WriteAllText($conversations, "{}", (New-Object System.Text.UTF8Encoding($false)))
    }
    if (Test-Path $uploads) {
        Get-ChildItem $uploads -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    }
    Write-Host "      $Label"
}

Write-Host ""
Write-Host "[1/5] 停止旧服务…"
foreach ($port in @(8020, 5175)) {
    $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($processId in ($connections | Select-Object -ExpandProperty OwningProcess -Unique)) {
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        Write-Host "      已停止端口 $port 的进程 $processId"
    }
}
Start-Sleep -Seconds 2

Write-Host "[2/5] 清空会话与上传…"
Clear-DemoState "会话与上传已清空"

Write-Host "[3/5] 启动后端与前端…"
Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8020" -WorkingDirectory $backend -WindowStyle Hidden | Out-Null
Start-Process -FilePath $python -ArgumentList "serve.py", "5175", (Join-Path $root "frontend\dist") -WorkingDirectory $root -WindowStyle Hidden | Out-Null

$ready = $false
for ($i = 0; $i -lt 120; $i++) {
    try {
        $response = Invoke-WebRequest "$backendUrl/health" -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    Start-Sleep -Milliseconds 500
}
if (-not $ready) {
    Write-Host "[X] 后端启动失败，请手动运行 启动DataPilot.bat 排查" -ForegroundColor Red
    exit 1
}
Write-Host "      后端就绪；前端 $frontendUrl"

Write-Host ""
Write-Host "[4/5] 逐句自检…"
$selfcheck = Join-Path $here "demo_selfcheck.py"
& $python $selfcheck
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "[!] 自检有不符合项，建议先处理再录" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "[4.4/5] 预热检索与跨源模型（跨源首问冷启动约 10-50 秒，预热后约 1 秒）…"
try {
    $askUrl = "$backendUrl/api/ask"
    $null = Invoke-RestMethod -Uri $askUrl -Method Post -ContentType "application/json" -TimeoutSec 180 `
        -Body (@{ question = "销售额的统计口径是什么？" } | ConvertTo-Json)
    $null = Invoke-RestMethod -Uri $askUrl -Method Post -ContentType "application/json" -TimeoutSec 180 `
        -Body (@{ question = "华东区 2024 年销售额是多少，同时统计口径是什么？"; conversation_id = "warmup-0001" } | ConvertTo-Json)
    Write-Host "      预热完成，跨源镜头可控制在 1 秒内" -ForegroundColor Green
} catch {
    Write-Host "      [!] 预热失败：$($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "          可先在页面上手动问一次跨源问题，再开始录制" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "[4.5/5] 自检会写会话，这里再清一次，保证开录时侧栏为空…"
Clear-DemoState "已再次清空，开录状态干净"

Write-Host "[5/5] 打开演示页面…"
Start-Process $frontendUrl | Out-Null

Write-Host ""
Write-Host "============================================================"
Write-Host "  提词卡（V1.1 精简版 · 总长 3:50 · 按顺序连续问，不要插问）"
Write-Host "============================================================"
$cue = @(
    @("0:00", "双击 一键启动DataPilot.bat（页面已自动打开就从这里开始）", "一键启动、零 Node、离线可跑"),
    @("0:14", "客户数量是多少？ / 有多少张专辑？ / 一共有多少首歌？", "59 / 347 / 3503，规则路径毫秒级"),
    @("0:40", "各国家销售额排名 -> 那第二名呢 -> 第三名呢", "USA 523.06 / Canada 303.96 / France 195.10（3ms 复用）"),
    @("1:15", "2024年每月销售额 / 各国家销售额占比 / 各国家各音乐类型销售额分布", "折线 12 点 / 环图 9 段 / 桑基 15 节点"),
    @("1:45", "展开技术详情：表定位 -> SQL -> 参数 -> 语义校验", "只指不滚太多，每块停 2 秒"),
    @("2:05", "一共有多少未客户？ / Iron Maiden的销量", "59（含纠正依据）/ 140 首"),
    @("2:21", "销售额增长率是多少 -> 2023到2024年", "先澄清，补充后 1.69%"),
    @("2:43", "华东区 2024 年销售额是多少？ -> 这个结果的依据是什么？", "316000 + 口径同屏（必须预热）"),
    @("3:03", "退款政策是什么？（点引用来源，划过高亮原文）", "文件名 / 章节 / 原文回链"),
    @("3:23", "预测下个月的销售额", "明确拒答 + 两个替代问法"),
    @("3:35", "收尾：鼠标停在版本号与左侧数据源", "V1.0.1 · 369 tests · 一键复现")
)
foreach ($row in $cue) {
    Write-Host ("  {0,-7} {1}" -f $row[0], $row[1])
    Write-Host ("          -> {0}" -f $row[2]) -ForegroundColor DarkGray
}
Write-Host ""
Write-Host "  录制：Win+G 或 OBS；1080p；必须带字幕；不要露出 Key 与姓名"
Write-Host "  详细脚本：outputs\DataPilot-演示视频脚本-V1.1-精简版.md"
Write-Host ""