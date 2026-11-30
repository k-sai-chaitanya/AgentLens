# The gate the engine must pass before anything is called done.
#
#   .\scripts\check.ps1            # ruff, mypy, pytest
#   .\scripts\check.ps1 -Live      # adds one real model run on the golden sample
#   .\scripts\check.ps1 -Live -File sheet1.csv
#
# -Live needs `scripts\env.local.ps1` (copy `env.example.ps1`); without it the provider
# fails closed with exit 2, which is the intended behaviour, not a test failure.

[CmdletBinding()]
param(
    [switch]$Live,
    [string]$File = "tests\fixtures\golden\support_sample.csv"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$cli = Join-Path $root ".venv\Scripts\agentlens.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "No .venv at $python. Create it once: python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e `"engine[dev,api,db]`""
}

# Loaded before pytest so the PostgreSQL integration tests see AGENTLENS_TEST_DATABASE_URL, and
# before -Live so the judge run sees the model settings. Missing file is fine: those tests skip.
$envFile = Join-Path $PSScriptRoot "env.local.ps1"
if (Test-Path -LiteralPath $envFile) { . $envFile }

Push-Location $root
try {
    Write-Host "== ruff =="
    & $python -m ruff check engine
    if ($LASTEXITCODE -ne 0) { throw "ruff failed" }

    Write-Host "== mypy =="
    & $python -m mypy engine\src
    if ($LASTEXITCODE -ne 0) { throw "mypy failed" }

    Write-Host "== pytest =="
    & $python -m pytest -o addopts="" -q
    if ($LASTEXITCODE -ne 0) { throw "pytest failed" }

    if ($Live) {
        Write-Host "== live judge: $File =="
        & $cli evaluate $File --judge llm --out "reports\live-check.json"
        $code = $LASTEXITCODE
        Write-Host "exit $code (0 pass, 1 fail, 2 error, 4 inconclusive)"
    }
} finally {
    Pop-Location
}
