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
        $out = "reports\live-check.json"
        & $cli evaluate $File --judge llm --out $out
        $code = $LASTEXITCODE
        Write-Host "exit $code (0 pass, 1 fail, 2 error, 4 inconclusive)"

        # Exit 0 and 4 both look fine to a caller, so the report itself decides whether the model
        # actually judged: a fake judge or a rejected run must not pass this check.
        if (-not (Test-Path -LiteralPath $out)) { throw "the live run wrote no report at $out" }
        $report = Get-Content -LiteralPath $out -Raw | ConvertFrom-Json
        $calls = $report.judge_calls
        $failed = [int]$calls.invalid + [int]$calls.provider
        Write-Host ("judge {0} | calls {1} ok {2} failed {3} | evidence {4}/{5}" -f `
            $report.judge.name, $calls.total, $calls.ok, $failed, $report.evidence.valid, $report.evidence.total)
        if ($report.judge.placeholder -or $report.judge.name -eq "fake") {
            throw "the run used the fake judge, not the model"
        }
        if ($failed -gt 0) { throw "$failed judge calls failed; see judge_errors in $out" }
        if ($code -eq 2) { throw "the live judge could not run: see the message above" }
        Write-Host "live judge ok"
    }
} finally {
    Pop-Location
}
