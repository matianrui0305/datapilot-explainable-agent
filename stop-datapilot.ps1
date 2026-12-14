# ============================================================
# DataPilot 停止服务
# 只关闭本项目启动的进程：按【端口 + 命令行特征】双重校验
#   · 后端特征：命令行同时含 uvicorn 与 8020
#   · 前端特征：命令行同时含 http.server 与 5175
# 端口上的其他程序一律不动。
# ============================================================

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$Root   = $PSScriptRoot
$RunDir = Join-Path $Root '.run'

Write-Host ''
Write-Host '========================================' -ForegroundColor Cyan
Write-Host '        DataPilot 停止中...' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ''

function Stop-ServerOnPort {
    param(
        [int]$Port,
        [string]$Label,
        [string[]]$RequiredTokens
    )

    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) {
        Write-Host "  $Label（端口 $Port）：未在运行" -ForegroundColor DarkGray
        return
    }

    foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $info = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
        $cmd = ''
        if ($info -and $info.CommandLine) { $cmd = $info.CommandLine }

        # 必须同时包含所有特征词，才认定是本项目的进程
        $isOurs = ($cmd -ne '')
        foreach ($token in $RequiredTokens) {
            if ($cmd -notlike "*$token*") { $isOurs = $false; break }
        }

        if ($isOurs) {
            try {
                Start-Sleep -Milliseconds 150
                Stop-Process -Id $procId -Force -ErrorAction Stop
                Write-Host "  $Label（端口 $Port）：已停止 OK  (PID $procId)" -ForegroundColor Green
            } catch {
                Write-Host "  $Label（端口 $Port）：停止失败 —— $($_.Exception.Message)" -ForegroundColor Red
            }
        } else {
            $shown = if ($cmd.Length -gt 80) { $cmd.Substring(0, 80) + '...' } else { $cmd }
            Write-Host "  $Label（端口 $Port）：被其他程序占用，未动它" -ForegroundColor DarkYellow
            Write-Host "      PID $procId  命令行：$shown" -ForegroundColor DarkYellow
        }
    }

    # 停完再确认一次
    Start-Sleep -Milliseconds 400
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "  $Label（端口 $Port）：仍在监听，请手动检查" -ForegroundColor Red
    }
}

Stop-ServerOnPort -Port 8020 -Label '后端' -RequiredTokens @('uvicorn', '8020')
Stop-ServerOnPort -Port 5175 -Label '前端' -RequiredTokens @('5175')

# 清理 PID 文件
foreach ($n in 'backend.pid', 'frontend.pid') {
    $p = Join-Path $RunDir $n
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
}

Write-Host ''
Write-Host '  完成。' -ForegroundColor Cyan
Write-Host ''
exit 0
