# AgentLens local environment
#
# Copy this file to `scripts/env.local.ps1` (gitignored) and fill in the values.
# `scripts/dev.ps1` and `scripts/check.ps1` source that file automatically.
# Never commit real keys; CI gets them from Jenkins credentials instead.

# `AGENTLENS_MODEL_BASE_URL` is the resource root only: the provider appends
# /openai/deployments/<deployment>/chat/completions?api-version=..., so pasting the portal's full
# ".../openai/responses?api-version=..." URL cannot work.
$env:AGENTLENS_MODEL_KIND = "azure"                              # azure | openai
$env:AGENTLENS_MODEL_API = "chat"                                # chat | responses
# For a Responses deployment (for example the private gpt-5.6-sol endpoint), set the full
# .../openai/responses?api-version=... URL and AGENTLENS_MODEL_API=responses. The chat provider
# keeps using the resource root and appends /openai/deployments/<name>/chat/completions itself.
$env:AGENTLENS_MODEL_BASE_URL = "https://<resource>.openai.azure.com"
$env:AGENTLENS_MODEL_API_KEY = "<key>"
$env:AGENTLENS_MODEL_DEPLOYMENT = "gpt-5-mini"                   # deployment name, not the family
$env:AGENTLENS_MODEL_API_VERSION = "2024-10-21"                  # azure only; raise it if the deployment rejects this
$env:AGENTLENS_MODEL_TOKEN_PARAM = "max_completion_tokens"       # gpt-5.x rejects max_tokens
$env:AGENTLENS_MODEL_MAX_RETRIES = "2"
$env:AGENTLENS_MODEL_TIMEOUT_SECONDS = "120"

# Which route reaches the endpoint depends on the machine, so test both before blaming the app.
#   TRUST_ENV=0, direct:   the right choice on a normal network; on a TLS-inspecting network it
#                          fails with "self-signed certificate in certificate chain".
#   TRUST_ENV=1, proxy:    the right choice behind the corporate proxy, and it needs a current root
#                          export (run .\scripts\export-tls-roots.ps1, then SSL_CERT_FILE below).
# A private-link resource additionally needs the VNet's DNS and route; a public-only resource reached
# from inside answers HTTP 403 "Public access is disabled. Please configure private endpoint."
# The provider names the failure: a TLS error, a 401 (key), a 403 (network policy) or a 404 (URL).
$env:AGENTLENS_MODEL_TRUST_ENV = "1"                             # 1 honours the system proxy, 0 bypasses it

# Corporate TLS inspection (Forcepoint, Zscaler, ...) signs the endpoint with its own root, so
# verification fails until that root is trusted. Build the bundle once with
# `.\scripts\export-tls-roots.ps1` and uncomment this. httpx honours SSL_CERT_FILE only while
# AGENTLENS_MODEL_TRUST_ENV stays 1.
# $env:SSL_CERT_FILE = "$env:LOCALAPPDATA\AgentLens\tls-roots.pem"

# Optional: one JSONL line per HTTP attempt, useful when a gateway misbehaves.
# $env:AGENTLENS_MODEL_CALL_LOG = "reports\model-calls.jsonl"

# Optional: cost accounting, USD per 1M tokens. Set both or neither.
# $env:AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK = "0"
# $env:AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK = "0"

# Audio transcription. Without these, audio is detected and refused with a reason; it is never
# parsed as text. Use a transcription deployment (Whisper / gpt-4o-transcribe / Azure Speech),
# not the chat deployment.
$env:AGENTLENS_TRANSCRIBE_KIND = "none"                          # azure | openai | none
$env:AGENTLENS_TRANSCRIBE_BASE_URL = "https://<resource>.openai.azure.com"
$env:AGENTLENS_TRANSCRIBE_API_KEY = "<key>"
$env:AGENTLENS_TRANSCRIBE_DEPLOYMENT = "whisper"
$env:AGENTLENS_TRANSCRIBE_API_VERSION = "2024-06-01"
# $env:AGENTLENS_TRANSCRIBE_LANGUAGE = "en"
# $env:AGENTLENS_TRANSCRIBE_MAX_RETRIES = "0"
# $env:AGENTLENS_TRANSCRIBE_TIMEOUT_SECONDS = "120"

# Phase 8 database. The role and both databases are created once, as a superuser:
#   CREATE ROLE agentlens LOGIN PASSWORD 'agentlens';
#   CREATE DATABASE agentlens OWNER agentlens;
#   CREATE DATABASE agentlens_test OWNER agentlens;
# Run those as separate statements: CREATE DATABASE cannot run inside a transaction block, so a
# multi-statement batch in pgAdmin fails and rolls the whole batch back.
# Jenkins supplies its own URL as a credential; never commit a real one.
$env:AGENTLENS_DATABASE_URL = "postgresql+psycopg://agentlens:agentlens@127.0.0.1:5432/agentlens"

# Only the PostgreSQL integration tests use this one. They migrate it to head, write test rows and
# drop the schema again, so it must be a throwaway database.
$env:AGENTLENS_TEST_DATABASE_URL = "postgresql+psycopg://agentlens:agentlens@127.0.0.1:5432/agentlens_test"

# Phase 8 authentication. Leave it commented for local development: unset means `/v1` is open.
# Set it on a shared machine (the VM) and every `/v1` route except `/v1/health` needs
# `Authorization: Bearer <token>`. `/api` is a development surface and is not covered.
# $env:AGENTLENS_API_TOKEN = "<shared-secret>"
