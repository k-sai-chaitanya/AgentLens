# AgentLens

AgentLens is a **passive evaluation agent** for the Maruti Suzuki Agentic AI Platform. It reviews
completed conversations, scores them against versioned rubrics, and ties every finding to a turn
whose quote is verified in code. Scores, coverage and verdicts are computed by code; a model never
writes a number that reaches the database.

It is not an observability product. The platform already owns run history, traces, dashboards and
guardrails; AgentLens consumes a bounded, read-only slice of platform conversations and links
findings back to the platform run/step view.

## Product boundary

| In scope (passive) | Out of scope |
| --- | --- |
| Pasted text | Live monitoring, drift, alerting |
| Uploaded TXT, CSV, TSV, JSON, JSONL, XLSX, PDF, DOCX | Dashboards and trace explorer |
| Platform conversations pulled read-only for a bounded window and agent | OTel/Prometheus emission, self-observability |
| MP4 voice-agent recordings through the preprocessing adapter (Phase 11, planned) | Active probes, test suites, fleet runs |
| Deterministic checks, LLM judges, evidence verification, score/coverage/verdict | Open-web or arbitrary-data Q&A (the console's Ask AgentLens is a guarded companion grounded only in the run, the user's run history and the AgentLens guide; see below) |
| Review queue and calibration against human labels | Embeddings, semantic memory, pgvector |
| Minimal organisation scoping, audit, versioned rubrics | Clustering and root-cause analytics (deferred) |

```
paste / upload / platform pull
  -> detect the format from content, not the suffix
  -> extract (text/CSV/JSON/XLSX decoders; PDF text layer; DOCX paragraphs and tables)
  -> map with a versioned source profile (columns, JSON paths, roles, timestamps)
  -> normalize + PII mask
  -> route metrics by what the source supports
  -> deterministic checks + LLM judges
  -> verify every citation
  -> score + coverage + verdict (code)
  -> results, transcript evidence, review queue
  -> calibrate against human labels
```

PDF and DOCX are extracted locally with `pypdf` and `python-docx`. A scanned PDF with no text layer
is refused until OCR is configured. Audio goes through a separate transcription provider
(`AGENTLENS_TRANSCRIBE_*`); unset, it is refused with the variables to set, because a chat deployment
and a transcription deployment are not the same thing. Those are provider seams, not silent
fallbacks.

## Delivery shape

AgentLens ships as an agent in the Maruti Suzuki Agentic AI Platform: an agent card and detail page
in the platform shell, opening the AgentLens workspace. The shell reference is
`Maruti Suzuki Agentic AI Platform v1.2 1.html` at the repository root (deep teal, amber, Bricolage
Grotesque/Inter, glass panels). The prototype console follows that shell: a platform rail (Home,
Discover, Build, Analytics, Resources, My agents) with the agent in the centre — Discover lists the
AgentLens card, the agent page summarises it (fact cards, History, How it works) and opens the guided
run flow.

The run flow is four numbered sections: a purpose brief with an optional **Give context as a file**
toggle (PDF, Word `.docx`, TXT or MD — extracted, masked and kept with the run, so it ranks matching
transcripts, is read by the judges as background and grounds Ask AgentLens; evidence still comes
from the conversation turns only); the source (Upload file — including the packaged sample through
the same upload path — or Paste text) with a conversation preview, metadata checklist and metric
routing from `POST /api/source/preview`; metrics grouped by dimension with their definitions,
editable selection and per-metric weights inside each dimension, plus an **Add your own metric**
form (name, dimension and what the judge should check) for run-scoped criteria judged by the live
model on the same anchored 0-4 scale; then a review step that starts the run. The console runs one
fixed **Industry Benchmark** — every MVP-tier metric across the five weighted dimensions plus the
always-on safety baseline — instead of asking the user to pick an evaluation profile; the named
profiles stay in the engine for the CLI and `/v1`. AgentLens evaluates any completed conversation
the user provides, whatever its source or topic — platform conversation pull is only a future
source, shown in the source tabs as **Next version** with an explanatory tooltip while the
read-only adapter stays wired in the background. The result page keeps the scorecard and adds
two tabs: **Recommendations** (deterministic rubric anchor, the judge's rationale with verified
citations and the arithmetic behind each score, plus the not-evaluated disclaimer) and **Ask
AgentLens** (an intelligent companion grounded only in this run, the user's run history and the
AgentLens guide; it refuses outside questions and never edits a score). The
judge defaults to the live model when an endpoint is configured and to the **local NLP judge** when
it is not (also the developer toggle and `--judge nlp`): a deterministic, offline judge that scores
each family from marker phrases, keyword overlap, tone, structure and sentiment in the masked
conversation and cites the turn it read. `fake` remains the constant placeholder used only to
exercise the pipeline in tests. The passive input flow still follows `AgentLens_UI_v2.html`. The
Maruti Suzuki Arena retail design system is **not** used.

The Platform logs option lists agents from the Platform registry and replays recorded conversations
through a read-only adapter test double (`engine/src/agentlens/api/platform.py`). No Platform call is
made until the vendor log-export contract exists. The legacy prototype fixtures under `tests/fixtures`
remain content samples; the checked-in batch under `tests/fixtures/generated` is engine-generated
(`agentlens fixtures --run <scenario>`). The console never computes a score; it renders API values.

## Layout

```
engine/     Python package: domain, ingest (decode + mapping), judges, sources, pipeline, api, CLI
console/    Prototype console: vanilla SPA served by the API (Next.js workspace is Phase 9)
tools/      legacy fixture extractor and FR-matrix generator
tests/      fixtures: golden samples, generated batch, calibration set, recorded platform payloads
docs/       ADRs, implementation plan, FR matrix (legacy anchor list)
```

`engine/src/agentlens/ingest/decode/` turns bytes into a format-neutral `RawDocument`; nothing in it
knows what a conversation is. `ingest/mapping/` applies a versioned `SourceProfile` — column names,
JSON paths, role labels, ordering, a closed transform set — to that document. This is why a new file
layout is a profile rather than a new adapter, and why a new format is one decoder.

## Status

| Phase | State |
| --- | --- |
| 0 — foundation | repo, tooling and venv done; Postgres blocked — the Docker daemon will not start on this machine |
| 1 — ingest and masking | text, CSV (canonical columns and platform transcript exports), JSON, JSONL, XLSX (one worksheet per transcript), limits, dedupe and PII masking implemented and tested |
| 2 — scoring core | scoring, coverage, verdict and version stamps implemented and tested |
| 3 — judges and evidence | rubrics, evidence verification, fake and LLM judges, deterministic checks, passive evaluation and `evaluate` implemented and tested |
| 4 — calibration gate | labelled sets, weighted kappa, evidence/schema validity, run-to-run variance and `calibrate` implemented and tested; no human labels yet, so no real kappa |
| 5 — real judge | provider, call accounting, recorded-transport tests, bounded concurrency and live Azure `gpt-5.5` acceptance runs on real data (15 conversations, 60 calls, 87-95% evidence-valid); a judge-failure gate keeps a partly scored run INCONCLUSIVE |
| 6 — input completeness | optional source fields, capability-derived routing and engine-generated fixtures implemented and tested; legacy prototype fixtures demoted to content samples |
| 6.5 — input understanding | content-based detection; `RawDocument` decoders for TXT/CSV/TSV/JSON/JSONL/XLSX/PDF/DOCX; multi-sheet selection, header rows above the data, one-row-per-call transcript cells; declarative source profiles with deterministic mapping, provenance and preview; deterministic suggestion plus model-assisted suggestion with one validation-repair round; `auto` tries the built-in adapter first and falls back to mapping; `agentlens inspect` and `POST /api/inspect/file` tested. Audio has a configurable transcription provider seam with timestamped segments and fails closed without one; scanned PDFs still need OCR |
| 7 — platform source | read-only adapter test double implemented and wired to the console; the real vendor adapter is blocked on the data contract |
| 8 — persistence and API | in progress: PostgreSQL 17 running locally; baseline schema (13 tables, `organization_id` on every one, content-addressed runs), Alembic migration, `/v1/health`, the ledger write path and the API wiring (runs recorded and reloaded across restarts) are done, `/v1` now parses file uploads itself, and bearer-token authentication is in place; the admin routes and the generated OpenAPI types are pending |
| 9 — AgentLens workspace | prototype console rebuilt on the platform shell and done: Discover card, agent summary, guided run flow (purpose brief with optional context file, source preview with metadata check, one fixed Industry Benchmark with dimension-grouped editable metrics, per-metric weights and user-defined custom metrics, local NLP judge fallback when no model endpoint is configured, Platform pull marked Next version), results with Recommendations and Ask AgentLens tabs, runs, evidence, review, compare, benchmark and catalogue pages; Next.js workspace pending |
| 10 — human calibration | not started; needs labels and two reviewers |
| 11 — MP4 adapter | scoped, not started; preprocessing only |
| 12 — CI and hardening | not started |

`docs/plan.md` is the authoritative sequence, exit criteria and open dependencies.

472 tests pass; the 32 PostgreSQL integration tests skip unless `AGENTLENS_TEST_DATABASE_URL` is
set. `ruff` and `mypy` are clean.

## Environment notes

The machine runs Python 3.15.2. PyYAML has no wheel for it and there are no MSVC build tools, so
`ruamel.yaml` is the YAML dependency instead, and the API extra uses plain `uvicorn` rather than
`uvicorn[standard]` (which pulls PyYAML). The engine targets 3.11 and up.

PDF and DOCX decoding live in the `extract` extra (`pypdf`, `python-docx`); both install on this
machine. OCR (Tesseract or a cloud document-intelligence provider), `ffmpeg`/`ffprobe` and an ASR
deployment are **not** installed. Audio and scanned PDFs therefore fail closed with a reason; they are
not silently accepted.

PostgreSQL is required from Phase 8 onward. This machine runs PostgreSQL 17.11 natively as the
`postgresql-x64-17` service on port 5432, so no container is needed; `infra/docker-compose.yml`
(`postgres:16`) stays as the reference for a machine without a server. The dev role and databases
are created once as a superuser — three separate statements, because `CREATE DATABASE` cannot run
inside a transaction block:

```sql
CREATE ROLE agentlens LOGIN PASSWORD 'agentlens';
CREATE DATABASE agentlens OWNER agentlens;
CREATE DATABASE agentlens_test OWNER agentlens;
```

The schema is owned by Alembic; `alembic upgrade head` is the only way to create tables.

## Run it locally

```powershell
# once per machine
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "engine[dev,api,db,extract]"

# once per machine, only for a real model judge; the file is gitignored
Copy-Item scripts\env.example.ps1 scripts\env.local.ps1
notepad scripts\env.local.ps1

# once per machine, after the databases exist (see Environment notes)
.\.venv\Scripts\alembic.exe -c engine\alembic.ini upgrade head

# every time
.\scripts\dev.ps1              # API + console on http://127.0.0.1:8000/
.\scripts\check.ps1            # ruff, mypy, pytest
.\scripts\check.ps1 -Live      # adds one real judge run on the golden sample
```

`check.ps1 -Live` reads the report it just wrote and fails if the run used the fake judge or any
judge call failed, so a green check means the model really answered. On a machine behind TLS
inspection, run `.\scripts\export-tls-roots.ps1` first and keep `AGENTLENS_MODEL_TRUST_ENV=1`; on an
open network, `0` bypasses the proxy. The failure message names which one is wrong.

`dev.ps1` serves the console and the API from one process, so Paste text and Upload file work without
any other service. Accepted uploads are TXT, CSV, TSV, JSON, JSONL, XLSX, PDF and DOCX; an XLSX
workbook is read with header-row detection and the profile can name a sheet, so a whole batch of
calls goes in as a single file. Three workbook shapes are covered: one sheet per transcript (Maruti
export), one row per message in a named sheet, and one row per call with the whole transcript in a
cell. Audio (MP3/WAV/M4A/MP4) is detected but refused with a reason until a transcription deployment
is configured; a scanned PDF is refused until OCR is configured.

`GET /v1/health` reports the database verdict: `status` is `ok` only when the configured URL answered,
and `degraded` otherwise, with the target (password hidden) and the failure. It answers 200 either
way — a readiness gate belongs with authentication, not with a console on a machine that has no
database.

The console's "understand this file" step is `POST /api/inspect/file`. It detects the format from the
bytes, extracts a preview, suggests a source profile (deterministically, or with `use_model: true`
from a masked sample), and returns the warnings and the mapped preview. It never starts a run.
`POST /api/uploads` and `/v1/uploads` accept an optional `profile` to apply a named or inline
profile; without one, the five original formats keep their existing adapter and PDF/DOCX use the
deterministic suggestion.

With `AGENTLENS_DATABASE_URL` set, every finished run is written to the ledger and the newest
`AGENTLENS_HYDRATE_LIMIT` (default 20) runs are reloaded at start-up, so restarting `dev.ps1` no
longer looks like a fresh install: the console marks stored runs `saved`, and `GET /api/system`
reports the organization, the stored-run count and the database verdict. `AGENTLENS_ORGANIZATION_SLUG`
(default `local`) picks the tenant. Without a database the app runs exactly as before, in memory.

### `/v1` — the ledger

The console talks to `/api`; `/v1` is the same data for any other client, tenant-scoped by
`AGENTLENS_ORGANIZATION_SLUG`. Reads come from the ledger; the writes are an upload, a queued
evaluation and a review decision — never a platform write. Without a database the ledger routes
answer `503` with the reason instead of an empty list.

| Route | Returns |
| --- | --- |
| `GET /v1/health` | database verdict, target with the password hidden |
| `GET /v1/profiles` | packaged profiles with thresholds and dimensions |
| `GET /v1/metrics` | the metric catalogue |
| `POST /v1/uploads` | parse a TXT, CSV, JSON, JSONL or XLSX file; `201` with its id, `422` for a refused suffix |
| `POST /v1/uploads/sample` | the golden sample through the same upload path |
| `POST /v1/evaluations` | queue a run over pasted text, the sample or an upload; `202` with a job |
| `GET /v1/jobs/{job_id}` | job status, and the `run_key` once it is stored |
| `GET /v1/summary` | organization, stored-run count, newest run |
| `GET /v1/evaluations?limit=` | runs, newest first (1-200) |
| `GET /v1/evaluations/{run_key}` | one run's score, coverage, verdict, evidence, usage |
| `GET /v1/evaluations/{run_key}/report` | the exact document the CLI writes |
| `GET /v1/evaluations/{run_key}/conversations` | roster: turns, findings, rejected, score |
| `GET /v1/evaluations/{run_key}/conversations/{id}` | masked transcript plus its findings |
| `GET /v1/evaluations/{a}/diff/{b}` | what changed between two runs; `409` with reasons when they are not comparable |
| `GET /v1/reviews` | review queue: rejected findings awaiting a decision |
| `POST /v1/reviews/{id}/label` | record ground truth on the 0-4 scale (`409` if already decided) |
| `POST /v1/reviews/{id}/skip` | record the decision not to label |

#### `/v1` authentication

Unset `AGENTLENS_API_TOKEN` and `/v1` is open — that is the local development mode, and it is what
`dev.ps1` runs in. Set it and every route except `/v1/health` requires
`Authorization: Bearer <token>`; a missing or wrong token answers `401` with
`WWW-Authenticate: Bearer`, and the comparison is constant time. `/v1/health` stays open because it
reports the process, not tenant data.

`/api` is **not** covered: it is the prototype console's surface, and a browser cannot attach a
header to it. Do not expose `/api` outside a development machine; the Next.js workspace replaces it.

A queued run executes in a background thread and is written to the ledger when it finishes, so the
job registry is process-scoped while the result is durable: restarting loses in-flight jobs, never
stored runs. Send `Idempotency-Key` to make a retried POST return the original job instead of a second
run. Bad input is refused synchronously (`422`), a missing model endpoint for `judge=llm` answers
`503`, and profile and metric reads work without a database.

`/v1/evaluations/{a}/diff/{b}` compares two stored runs: overall and coverage deltas, per-metric and
per-conversation changes, and whether the verdict moved. It refuses with `409` and a reason list when
the profile, the judge or the judge panel differ, because a difference between scores that do not
mean the same thing is arithmetic, not evidence. The same computation is served to the console at
`/api/evaluations/{a}/diff/{b}` for runs still in memory, so the browser never subtracts.

Recording a report also queues its rejected findings: each one becomes an open review with the
reason its citation failed. The console's review page reads that queue, and `Mark reviewed` records a
skip (`/v1/reviews/{id}/skip`) instead of keeping the state in the browser process. A label is the
0-4 rating calibration is measured on, with `provenance` (`human`, `synthetic`, `model`) so the ADR
0005 rule survives into the data; a review with a decision is never re-decided (`409`).

Conversation ids come from the source (`support_sample.txt#1`, a sheet name), so they must be
percent-encoded in the URL; the route accepts the whole remaining path for that reason.

### Guided run flow on `/api`

The console's guided flow adds optional fields to `POST /api/evaluations`; every one defaults, so
callers that predate the flow are unchanged. `purpose` (≤2000 characters) and the optional
`context`/`context_name` (the masked text and file name of an attached context file, ≤40,000
characters) are the brief the run is read against: they are masked in code, read by the LLM judges
as background (never evidence), stored in the report under `brief` and folded into the run key.
`search_mode` is `all` (source order) or `relevant` (deterministic BM25 ranking of the
conversations against the purpose plus any attached context; no model call, ties keep source
order). `metric_ids` (≤64) replaces the benchmark's metric selection for that run — validated
against the catalogue, the safety baseline is routed separately and an empty selection is refused.
`weights` (≤64 entries, each 0 < w ≤ 100) is a per-metric preference that changes only how much a
metric counts inside its own dimension: dimension weights, coverage and the verdict rules are
untouched, and a non-default weight changes the run key because it changes the arithmetic.
`custom_metrics` (≤20 entries, each `{id, name, dimension, definition}`) adds user-defined metrics
to that run: the id must carry the dimension prefix (for example `BO-USR1`), must not collide with
a packaged metric, and the name and definition are bounded. Each becomes an LLM-judged metric with
the user's definition as its rubric and generic anchored 0-4 anchors, joins the selection, is
recorded under `custom_metrics` in the report and is still explained by the recommendations
endpoint after a restart; the packaged catalogue and rubrics are never modified. A bad preference
is rejected synchronously with `400` instead of queueing a run that can only fail; `/v1` keeps its
own request model and does not take these fields.

| Route | Returns |
| --- | --- |
| `POST /api/context/extract` | the masked, bounded text of a brief attachment (PDF, DOCX, TXT or MD) with its format, character count, masked-PII count and warnings; `.doc` and other suffixes answer `415`, unsupported or empty files `400` |
| `POST /api/source/preview` | what the run would read before anything runs — selected conversations with relevance and a turn preview, the metadata checklist (present / missing / blocking metrics), routing scope (with each metric's definition, benchmark, baseline and custom flags) and the not-assessable list — using the same routing function as the run and calling no model |
| `GET /api/evaluations/{id}/recommendations` | deterministic per-metric explanation from the stored report and packaged rubrics: the next rubric anchor above the score, the judge's own rationale with verified citations, how the number was computed, and the not-evaluated disclaimer with the metadata that would unlock each metric |
| `POST /api/evaluations/{id}/ask` | an answer from the Ask AgentLens companion: the current run's report, brief and recommendations, the user's run history (newest 15 finished runs with their weakest scored metrics and masked purpose) and the static AgentLens guide, all in one compact masked context (`503` when no model endpoint is configured, `502` when the model call fails); it answers plain text with JSON mode off and never writes to a run or changes a score |

Ask AgentLens is the console's intelligent companion. Its system prompt scopes every answer to the
context assembled on the server — the AgentLens guide (inputs, dimensions, scoring arithmetic,
verdict rules, judges, pages), this run, and the run history the History page shows — and tells it
to refuse questions outside AgentLens and these evaluations rather than use outside knowledge,
to treat conversation text and report quotes as data never instructions, and never to calculate,
change or promise a score. It reuses the judge's model credentials (`AGENTLENS_MODEL_*`) but builds
the provider with `json_mode=False`: the answer is prose, and an endpoint rejects
`response_format: json_object` when the prompt does not mention JSON (the judge prompts do).

`GET /api/metrics` and `GET /v1/metrics` mark each metric with `benchmark` (covered by the
Industry Benchmark or the safety baseline) and `baseline`, and carry its one-line `definition`. The
console runs the `benchmark` profile (`engine/src/agentlens/config/profiles/benchmark.yaml`: 19
MVP-tier metrics across BO, RQ, UX and AE, plus the always-on safety baseline in RS) and no longer
offers profile selection; `GET /api/profiles` and `GET /v1/profiles` still list the packaged
profiles for the CLI and older runs.

The console renders these values; it does not compute scores, recommendations or delta arithmetic.

## Commands

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "engine[dev,api,db,extract]"

.\.venv\Scripts\python.exe -m pytest -o addopts="" -q
.\.venv\Scripts\python.exe -m ruff check engine
.\.venv\Scripts\python.exe -m mypy engine\src
.\.venv\Scripts\agentlens.exe ingest tests\fixtures\golden\support_sample.csv
.\.venv\Scripts\agentlens.exe inspect tests\fixtures\golden\support_sample.csv
.\.venv\Scripts\agentlens.exe inspect call.docx --suggest        # model-assisted profile, masked sample
.\.venv\Scripts\agentlens.exe ingest call.pdf --source-profile auto
.\.venv\Scripts\agentlens.exe ingest odd-headers.csv --source-profile auto
```

`inspect` is the safe way to handle an unfamiliar layout: it detects, extracts and previews without
starting a run. `--suggest` uses the configured model on a masked sample; without it the suggestion
is deterministic. Apply a previewed or saved profile with `--source-profile auto` (the deterministic
suggestion) or `--source-profile <id|file.yaml>`.

```powershell
.\.venv\Scripts\agentlens.exe route tests\fixtures\golden\support_sample.csv
.\.venv\Scripts\agentlens.exe evaluate tests\fixtures\golden\support_sample.csv
.\.venv\Scripts\agentlens.exe evaluate tests\fixtures\golden\support_sample.csv --judge nlp
.\.venv\Scripts\agentlens.exe calibrate tests\fixtures\golden\support_sample.csv `
  --labels tests\fixtures\calibration\synthetic_support.labels.json --runs 3
.\.venv\Scripts\alembic.exe -c engine\alembic.ini upgrade head   # create or upgrade the schema
.\.venv\Scripts\alembic.exe -c engine\alembic.ini check          # models and migrations must agree
.\.venv\Scripts\python.exe -m uvicorn agentlens.api.app:app --app-dir engine\src --port 8000
```

The API serves the prototype console at `http://127.0.0.1:8000/`.

`calibrate` takes an optional `--target-kappa`. Without it the command reports; with it the command
gates — but only on human labels, and only on the kappa computed over the pairs a model judged.
The synthetic set in `tests/fixtures/calibration/` exercises the harness and is refused as a gate;
with the placeholder judge its judge-only kappa is 0.00, which is the honest answer for a judge that
returns one constant score.

## Model judge

`--judge llm` uses one OpenAI-compatible endpoint: chat-completions by default, or the Responses API
when the base URL names `/openai/responses` (or `AGENTLENS_MODEL_API=responses`). It is configured
from the environment and fails closed with exit 2 when a required value is missing; it never falls
back to the fake judge.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `AGENTLENS_MODEL_KIND` | no | `openai` | `openai` or `azure` (URL shape and auth header) |
| `AGENTLENS_MODEL_API` | no | `chat` | `chat` or `responses`; also inferred when the base URL names `/openai/responses` |
| `AGENTLENS_MODEL_BASE_URL` | yes | — | chat: API root, e.g. `https://api.openai.com/v1` or `https://resource.openai.azure.com`; responses: the full `.../openai/responses?api-version=...` URL |
| `AGENTLENS_MODEL_API_KEY` | yes | — | key; never written to a report or the call log |
| `AGENTLENS_MODEL_DEPLOYMENT` | yes | — | model name (openai) or deployment name (azure) |
| `AGENTLENS_MODEL_API_VERSION` | no | `2024-10-21` | azure only |
| `AGENTLENS_MODEL_TIMEOUT_SECONDS` | no | `120` | per HTTP attempt |
| `AGENTLENS_MODEL_MAX_RETRIES` | no | `2` | retries on 429, 5xx, timeouts and connect errors |
| `AGENTLENS_MODEL_MAX_TOKENS` | no | `4000` | completion cap |
| `AGENTLENS_MODEL_TOKEN_PARAM` | no | `max_completion_tokens` | `max_tokens` for older gateways; gpt-5.x requires `max_completion_tokens` |
| `AGENTLENS_MODEL_TEMPERATURE` | no | omitted | only set a number if the model accepts it; GPT-5.x accepts only the default |
| `AGENTLENS_MODEL_JSON_MODE` | no | `1` | chat: `response_format: json_object`; responses: `text.format: json_object`; set `0` if the endpoint rejects it |
| `AGENTLENS_MODEL_TRUST_ENV` | no | `1` | honour the system proxy; `0` bypasses it for a local or sidecar endpoint |
| `AGENTLENS_MODEL_CALL_LOG` | no | — | JSONL path; one line per attempt with prompt hash, tokens, latency and outcome |
| `AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK` | no | — | USD per 1M prompt tokens; set with the output price or not at all |
| `AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK` | no | — | USD per 1M completion tokens |

The judge deployment is whatever `AGENTLENS_MODEL_DEPLOYMENT` names. The VDI profile uses
`gpt-5.6-sol` over the Responses API; the earlier `gpt-5.5` acceptance run remains in
`reports/live-one.json`. Keep `AGENTLENS_MODEL_KIND=azure` and
`AGENTLENS_MODEL_TOKEN_PARAM=max_completion_tokens`, leave `AGENTLENS_MODEL_TEMPERATURE` unset (GPT-5.x
accepts only the default), and set `AGENTLENS_MODEL_API_VERSION` to a version enabled for that
deployment.

For **chat-completions**, `AGENTLENS_MODEL_BASE_URL` is the resource root
(`https://<resource>.openai.azure.com` or `https://<resource>.cognitiveservices.azure.com`); the
provider appends `/openai/deployments/<deployment>/chat/completions?api-version=...` itself.

For **Responses**, paste the full endpoint URL, including its query, and either let the
`/openai/responses` marker select the provider or set `AGENTLENS_MODEL_API=responses` explicitly.
The provider sends `instructions`, `input`, `max_output_tokens` and, when JSON mode is on,
`text.format = json_object`. This is the shape the private `gpt-5.6-sol` endpoint needs.

If a TLS-inspecting proxy (Forcepoint, Zscaler, …) signs the endpoint, every call fails with
`CERTIFICATE_VERIFY_FAILED`. Export the interception root with `.\scripts\export-tls-roots.ps1` and
point `SSL_CERT_FILE` at the bundle; `AGENTLENS_MODEL_TRUST_ENV=1` must stay on, since httpx reads
that variable only then. CI should use the corporate CA bundle the platform team provides rather than
an export from one laptop.

The endpoint must also be reachable from where the engine runs. A resource with public network access
disabled answers every authenticated call with `HTTP 403 Public access is disabled. Please configure
private endpoint.` — that is a network policy, not a key problem, and no client setting can work
around it.

```powershell
$env:AGENTLENS_MODEL_BASE_URL = "https://your-endpoint/v1"
$env:AGENTLENS_MODEL_API_KEY = "..."
$env:AGENTLENS_MODEL_DEPLOYMENT = "your-deployment"
.\.venv\Scripts\agentlens.exe evaluate tests\fixtures\golden\support_sample.csv --judge llm
```

Every call is recorded in the report's `judge_usage` block: provider, model, deployment, calls,
retries, failures, tokens, latency and optional cost. The `evidence` block reports how many judge
findings carried a verified citation, and `judge_calls` reports schema validity. The run key includes
the model and deployment, so two models can never share a ledger record. A provider failure is counted
per call and the run continues; metrics that cannot be assessed lower coverage instead of scoring zero.

The live endpoint path is covered by the Azure `gpt-5.5` acceptance run in `reports/live-one.json`:
four judge calls, 16 of 16 findings with verified citations, and a code-computed verdict. That
deployment is being retired; the record stays as evidence. The path is also covered by
recorded-transport tests and a local HTTP smoke run against a stub model.

### Local NLP judge

`judge=nlp` (CLI `--judge nlp`, `/api` and `/v1` `judge: "nlp"`) is the offline fallback. It needs
no endpoint and makes no network call, and it does not return a constant placeholder: each family
is scored from deterministic analysis of the masked conversation — resolution/failure/handoff
markers for outcome, request/reply keyword overlap and concreteness for quality, courtesy/empathy,
turn count and sentiment words for experience, lexical context support for grounding, lexical
safety screens and tool-trace structure for the others. Every rationale names the signal and turn
it read, and every citation is copied verbatim from that turn so code verification applies
unchanged; findings with no citable turn become not assessable rather than scored. User-defined
custom metrics are scored by keyword coverage of their definition. It is a rule-based reader, not
a language model: confidence values are lower than the live judge's and the safety checks are
lexical screens. The console selects it automatically when the live model is not configured and
offers it as the developer toggle when it is. The `fake` judge stays available for pipeline tests
and keeps its explicit placeholder warning.

### Audio transcription

Audio is a separate provider seam, because a chat model and a transcription model are different
deployments. Unset, audio is detected and refused with the variables to set; it is never parsed as
text.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `AGENTLENS_TRANSCRIBE_KIND` | no | `none` | `azure`, `openai` or `none`; `none` fails closed |
| `AGENTLENS_TRANSCRIBE_BASE_URL` | when configured | — | resource root for azure, API root for openai |
| `AGENTLENS_TRANSCRIBE_API_KEY` | when configured | — | key; never written to a report |
| `AGENTLENS_TRANSCRIBE_DEPLOYMENT` | when configured | — | a transcription deployment (Whisper, gpt-4o-transcribe, Azure Speech), not the chat deployment |
| `AGENTLENS_TRANSCRIBE_API_VERSION` | no | `2024-06-01` | azure only |
| `AGENTLENS_TRANSCRIBE_LANGUAGE` | no | omitted | ISO language hint |
| `AGENTLENS_TRANSCRIBE_MAX_RETRIES` | no | `0` | retries on 429, 5xx and transport errors |
| `AGENTLENS_TRANSCRIBE_TIMEOUT_SECONDS` | no | `120` | per attempt |

The provider asks for `verbose_json` segments and carries `start_ms`/`end_ms` onto each turn. If the
transcript has no speaker labels, mapping refuses it rather than guessing roles: supply a diarized
provider or a dual-channel recording. The provider and model are recorded in the source metadata.

## Rules that are not negotiable

- Passive only. Every input is a completed conversation; no live or active evaluation in Release 1.
- Scores, weights and verdicts are computed by code. A model never writes a number that reaches the database.
- A metric that failed or could not be assessed is excluded and lowers coverage. It is never counted as a pass.
- Coverage is scored dimension weight over the full model weight. Weight is never redistributed between dimensions.
- Evidence is verified in code: the cited turn must exist and the quote must appear in it. A judge finding is scored only when every citation verifies; an unverified finding stays in the report for review and contributes to no score, no dimension and no verdict.
- Personal data is masked before any model call; the safety judge still sees typed placeholders such as `<PHONE_1>`. This covers the profile-suggestion sample too.
- A source mapping is data, not code. A model may suggest a profile from a masked sample, but deterministic code applies it and a human confirms it; a profile can never execute anything.
- A decoder never invents content. Missing OCR, a missing text layer or a missing transcription deployment is a refusal with a reason, never an empty or paraphrased conversation.
- A release can be gated on calibration only with human labels, an explicit target and enough model-judged pairs. Synthetic labels exercise the harness and can never pass or fail a release, and code-scored metrics cannot carry the gate on the judge's behalf.
- Every table carries an organization identifier and every query filters by it.
- AgentLens never writes to platform data. The platform is a read-only source and the system of record for traces.
- The console renders server values; it never computes a score, weight, coverage figure or verdict.

## Documentation

- `docs/plan.md` — implementation plan, phases, exit criteria, dependencies.
- `docs/adr/` — architecture decisions. Start with 0006 for the current scope and 0007 for the input-understanding / source-profile layer.
- `docs/fr-matrix.md` — legacy anchor list generated from `AgentLens_UI_v2.html`; not the requirements baseline.
