param([int]$Port = 8000)

$ErrorActionPreference = 'Stop'
$backend = Split-Path $PSScriptRoot -Parent
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw 'Create backend/.venv and install dependencies first. See README.md.'
}
Push-Location $backend
try {
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port --reload --no-access-log
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}