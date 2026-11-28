# AgentLens local environment
#
# Copy this file to `scripts/env.local.ps1` (gitignored) and fill in the values.
# `scripts/dev.ps1` and `scripts/check.ps1` source that file automatically.
# Never commit real keys; CI gets them from Jenkins credentials instead.

$env:AGENTLENS_MODEL_KIND = "azure"                              # azure | openai
$env:AGENTLENS_MODEL_BASE_URL = "https://<resource>.openai.azure.com"
$env:AGENTLENS_MODEL_API_KEY = "<key>"
$env:AGENTLENS_MODEL_DEPLOYMENT = "<deployment-name>"
$env:AGENTLENS_MODEL_API_VERSION = "2024-10-21"                  # azure only
$env:AGENTLENS_MODEL_TOKEN_PARAM = "max_completion_tokens"       # gpt-5.x rejects max_tokens
$env:AGENTLENS_MODEL_MAX_RETRIES = "2"
$env:AGENTLENS_MODEL_TIMEOUT_SECONDS = "120"

# Optional: one JSONL line per HTTP attempt, useful when a gateway misbehaves.
# $env:AGENTLENS_MODEL_CALL_LOG = "reports\model-calls.jsonl"

# Optional: cost accounting, USD per 1M tokens. Set both or neither.
# $env:AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK = "0"
# $env:AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK = "0"
