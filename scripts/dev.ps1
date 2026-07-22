$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Run scripts/setup-local.ps1 first."
}

New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "data") | Out-Null

$apiJob = Start-Job -Name "procureflow-api" -ArgumentList $projectRoot, $python -ScriptBlock {
    param($root, $pythonExecutable)
    Set-Location $root
    & $pythonExecutable -m uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000
}
$webJob = Start-Job -Name "procureflow-web" -ArgumentList $projectRoot -ScriptBlock {
    param($root)
    Set-Location $root
    npm run dev:web
}

Write-Host "ProcureFlow API: http://localhost:8000/docs"
Write-Host "ProcureFlow Web: http://localhost:3000"
Write-Host "Press Ctrl+C to stop both services."

try {
    while (@($apiJob, $webJob).State -contains "Running") {
        Receive-Job -Job $apiJob, $webJob
        Start-Sleep -Milliseconds 500
    }
    Receive-Job -Job $apiJob, $webJob
}
finally {
    Stop-Job -Job $apiJob, $webJob -ErrorAction SilentlyContinue
    Remove-Job -Job $apiJob, $webJob -Force -ErrorAction SilentlyContinue
}
