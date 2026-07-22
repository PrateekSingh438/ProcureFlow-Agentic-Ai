$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$virtualEnvironment = Join-Path $projectRoot ".venv"
$python = Join-Path $virtualEnvironment "Scripts\python.exe"

Set-Location $projectRoot

if (-not (Test-Path -LiteralPath $python)) {
    python -m venv $virtualEnvironment
}

& $python -m pip install --upgrade pip setuptools wheel
& $python -m pip install --no-build-isolation -e "apps/api[dev]"
& $python -m pip install --no-build-isolation -e "mcp-servers"
npm install

if (-not (Test-Path -LiteralPath (Join-Path $projectRoot ".env"))) {
    Copy-Item -LiteralPath (Join-Path $projectRoot ".env.example") -Destination (Join-Path $projectRoot ".env")
}

New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "data") | Out-Null
& $python -m alembic -c "apps/api/alembic.ini" upgrade head

Write-Host "ProcureFlow is installed. Start it with: powershell -ExecutionPolicy Bypass -File scripts/dev.ps1"
