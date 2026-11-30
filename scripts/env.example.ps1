# AgentLens local environment
#
# Copy this file to `scripts/env.local.ps1` (gitignored) and fill in the values.
# `scripts/dev.ps1` and `scripts/check.ps1` source that file automatically.
# Never commit real keys; CI gets them from Jenkins credentials instead.

# `AGENTLENS_MODEL_BASE_URL` is the resource root only: the provider appends
# /openai/deployments/<deployment>/chat/completions?api-version=..., so pasting the portal's full
# ".../openai/responses?api-version=..." URL cannot work.
$env:AGENTLENS_MODEL_KIND = "azure"                              # azure | openai
$env:AGENTLENS_MODEL_BASE_URL = "https://<resource>.openai.azure.com"
$env:AGENTLENS_MODEL_API_KEY = "<key>"
$env:AGENTLENS_MODEL_DEPLOYMENT = "gpt-5-mini"                   # deployment name, not the family
$env:AGENTLENS_MODEL_API_VERSION = "2024-10-21"                  # azure only; raise it if the deployment rejects this
$env:AGENTLENS_MODEL_TOKEN_PARAM = "max_completion_tokens"       # gpt-5.x rejects max_tokens
$env:AGENTLENS_MODEL_MAX_RETRIES = "2"
$env:AGENTLENS_MODEL_TIMEOUT_SECONDS = "120"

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
