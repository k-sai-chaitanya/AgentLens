# Start the local AgentLens: FastAPI on one port, the prototype console served at "/".
#
#   .\scripts\dev.ps1              # reload on change
#   .\scripts\dev.ps1 -NoReload    # plain run, closer to how Jenkins starts it
#   .\scripts\dev.ps1 -Port 8100
#
# Model credentials come from `scripts\env.local.ps1` (copy `env.example.ps1`).
# Without that file the app still runs; only `judge=llm` fails, and it fails closed.

[CmdletBinding()]
param(
    [int]$Port = 8000,
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    throw "No .venv at $python. Create it once: python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e `"engine[dev,api,db,extract]`""
}

$envFile = Join-Path $PSScriptRoot "env.local.ps1"
if (Test-Path -LiteralPath $envFile) {
    . $envFile
    Write-Host "env   loaded scripts\env.local.ps1"
} else {
    Write-Host "env   scripts\env.local.ps1 not found - judge=fake only (see scripts\env.example.ps1)"
}

& $python -c "import agentlens" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "The engine is not importable. Run: $python -m pip install -e `"engine[dev,api,db,extract]`""
}

Write-Host "api   http://127.0.0.1:$Port/api/health"
Write-Host "ui    http://127.0.0.1:$Port/"
Write-Host ""

$uvicornArgs = @("-m", "uvicorn", "agentlens.api.app:app", "--port", "$Port")
if (-not $NoReload) { $uvicornArgs += "--reload" }

Push-Location $root
try {
    & $python @uvicornArgs
} finally {
    Pop-Location
}
