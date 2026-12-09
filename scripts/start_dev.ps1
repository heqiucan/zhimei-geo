param(
    [int]$Port = 8020,
    [switch]$BuildFrontend,
    [switch]$RestartIfRunning,
    [switch]$OpenBrowser
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
$envFile = Join-Path $root '.env'
$distIndex = Join-Path $root 'frontend/dist/index.html'
$baseUrl = "http://127.0.0.1:$Port"
$healthUrl = "$baseUrl/api/health"

if (-not (Test-Path -LiteralPath $python)) {
    throw '未找到 .venv 虚拟环境，请先运行 python -m venv .venv 并安装 backend/requirements.txt。'
}

if (-not (Test-Path -LiteralPath $envFile)) {
    Write-Warning '未检测到 .env 文件，将以本地开发兜底模式启动（免登录 + 本地 SQLite 兜底库）；如需连接本机 PostgreSQL，请复制 .env.example 为 .env 并填入 DATABASE_URL。'
}

$isRunning = $false
try {
    $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2 -ErrorAction Stop
    if ($health.service -eq 'zhimei-geo') {
        $isRunning = $true
    }
} catch {
    # 服务未在运行，继续正常启动
}

if ($isRunning -and -not $BuildFrontend -and -not $RestartIfRunning) {
    Write-Host "检测到智媒 GEO 服务已在 $baseUrl 运行。" -ForegroundColor Green
    if ($OpenBrowser) {
        Write-Host '正在为您打开浏览器...' -ForegroundColor Cyan
        Start-Process $baseUrl
    }
    exit 0
}

if ($isRunning -and ($BuildFrontend -or $RestartIfRunning)) {
    Write-Host "检测到旧版智媒 GEO 服务仍在端口 $Port 运行，正在重启为最新版本..." -ForegroundColor Yellow
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($procId in $pids) {
            if ($procId -gt 0) {
                Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            }
        }
        Start-Sleep -Milliseconds 800
    }
}

$needsBuild = $BuildFrontend -or -not (Test-Path -LiteralPath $distIndex)
if (-not $needsBuild) {
    $distTime = (Get-Item -LiteralPath $distIndex).LastWriteTimeUtc
    $srcDir = Join-Path $root 'frontend/src'
    if (Test-Path -LiteralPath $srcDir) {
        $newerSrc = Get-ChildItem -LiteralPath $srcDir -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTimeUtc -gt $distTime } |
            Select-Object -First 1
        if ($newerSrc) {
            Write-Host "检测到前端源码有更新（$($newerSrc.Name)），将自动重新构建..." -ForegroundColor Cyan
            $needsBuild = $true
        }
    }
}

if ($needsBuild) {
    Write-Host '正在构建最新前端页面...' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'frontend')
    try {
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw '前端构建失败。' }
    } finally {
        Pop-Location
    }
}

Push-Location $root
try {
    Write-Host '正在检查本机 PostgreSQL 数据库连通性...' -ForegroundColor Cyan
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $python scripts/init_db.py --check 2>$null
        $pgExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($pgExit -ne 0) {
        Write-Warning '本机 PostgreSQL 未就绪，后端将自动切换本地 SQLite 兜底库（tmp/dev_local_fallback.sqlite3）继续启动。'
    }

    Write-Host ''
    Write-Host '======================================================' -ForegroundColor Magenta
    Write-Host "  智媒 GEO · 医美企业版 正在启动: $baseUrl" -ForegroundColor Green
    Write-Host '  本地开发免登录已开启：打开浏览器自动进入工作台' -ForegroundColor Yellow
    Write-Host '  （如需关闭免登录恢复账号密码页，请在 .env 设置 DEV_AUTO_LOGIN=false）' -ForegroundColor Gray
    Write-Host '  提示: 按 Ctrl + C 或关闭本窗口即可停止服务' -ForegroundColor Gray
    Write-Host '======================================================' -ForegroundColor Magenta
    Write-Host ''

    if ($OpenBrowser) {
        $openerCmd = @"
`$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt `$deadline) {
    try {
        `$r = Invoke-RestMethod -Uri '$healthUrl' -TimeoutSec 1 -ErrorAction Stop
        if (`$r.service -eq 'zhimei-geo') {
            Start-Process '$baseUrl'
            break
        }
    } catch {}
    Start-Sleep -Milliseconds 500
}
"@
        Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $openerCmd) | Out-Null
    }

    & $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $Port --reload
} finally {
    Pop-Location
}
