param(
    [int]$Port = 8020,
    [switch]$BuildFrontend
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
$envFile = Join-Path $root '.env'

if (-not (Test-Path -LiteralPath $python)) {
    throw '未找到 .venv 虚拟环境，请先运行 python -m venv .venv 并安装 backend/requirements.txt。'
}

if (-not (Test-Path -LiteralPath $envFile)) {
    Write-Warning '未检测到 .env 文件，请先复制 .env.example 为 .env 并填入本机 PostgreSQL 的 DATABASE_URL。'
    exit 1
}

if ($BuildFrontend) {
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
    & $python scripts/init_db.py --check
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL 数据库连接失败，请检查 .env 中的 DATABASE_URL 与数据库服务状态。' }
    & $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $Port --reload
} finally {
    Pop-Location
}
