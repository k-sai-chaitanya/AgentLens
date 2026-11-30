# Export the Windows root store to a PEM bundle that SSL_CERT_FILE can point at.
#
#   .\scripts\export-tls-roots.ps1                        # every machine root
#   .\scripts\export-tls-roots.ps1 -Subject '*Forcepoint*'  # only the interception CA(s)
#
# Needed when a TLS-inspecting proxy signs the model endpoint: httpx then reports
# CERTIFICATE_VERIFY_FAILED. httpx reads SSL_CERT_FILE when AGENTLENS_MODEL_TRUST_ENV is 1.
# CI should point SSL_CERT_FILE at the corporate CA bundle the platform team provides, not at an
# export from one laptop.

[CmdletBinding()]
param(
    [string]$Path = (Join-Path $env:LOCALAPPDATA "AgentLens\tls-roots.pem"),
    [string]$Subject = "*"
)

$ErrorActionPreference = "Stop"

$roots = @(Get-ChildItem Cert:\LocalMachine\Root | Where-Object { $_.Subject -like $Subject })
if ($roots.Count -eq 0) {
    throw "no machine root certificate matches -Subject $Subject"
}

$directory = Split-Path -Parent $Path
if ($directory) {
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
}

$builder = New-Object System.Text.StringBuilder
foreach ($certificate in $roots) {
    [void]$builder.AppendLine("-----BEGIN CERTIFICATE-----")
    [void]$builder.AppendLine([Convert]::ToBase64String($certificate.RawData, 'InsertLineBreaks'))
    [void]$builder.AppendLine("-----END CERTIFICATE-----")
}

Set-Content -LiteralPath $Path -Value $builder.ToString() -Encoding ascii
Write-Host "exported $($roots.Count) root certificate(s) to $Path"
