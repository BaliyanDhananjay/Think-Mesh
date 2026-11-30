param([int]$Port = 5173)

$ErrorActionPreference = 'Stop'
$frontend = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $frontend '.tools'
if (Test-Path $tools) {
    $node = Get-ChildItem $tools -Directory -Filter 'node-v24*-win-x64' | Select-Object -First 1
    if ($node) { $env:PATH = "$($node.FullName);$env:PATH" }
}
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw 'Install Node.js 24 LTS first. See README.md.'
}
Push-Location $frontend
try {
    & npm.cmd run dev -- --port $Port
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}