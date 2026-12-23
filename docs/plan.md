# AgentLens implementation plan

Status: accepted 2026-11-19
Supersedes: the Release 1 phase table in the original solution architecture
Companion decision: `docs/adr/0006-passive-scope-and-platform-agent.md`

## 1. Product

AgentLens is a **passive evaluation agent** in the Maruti Suzuki Agentic AI Platform. It reviews
completed conversations, scores them against versioned rubrics, and ties every finding to a turn
whose quote is verified in code. It is read-only toward platform data and owns only its own
evaluation records.

It is not an observability product. The platform already provides run history, trace APIs,
dashboards and guardrails; AgentLens consumes a bounded, read-only slice of platform conversations
and links findings back to the platform run/step view.

### Release 1 definition of done

1. A person finds the AgentLens agent card in the platform, adds it, and opens the AgentLens
   workspace.
2. They start an evaluation from pasted text, an uploaded file, or a bounded platform pull.
3. The engine masks PII, routes metrics by what the source actually supports, runs deterministic
   checks and LLM judges, verifies every citation, and computes score, coverage and verdict in code.
4. The workspace shows the run result, the transcript with verified evidence, the review queue and
   run history. Every number comes from the API.
5. A calibration report over human labels can pass or fail against an explicit target kappa.

## 2. Architecture

```
Maruti Suzuki Agentic AI Platform (vendor-owned)
  agent catalogue -> AgentLens card -> agent detail -> permission grant
        |
        |  read-only service identity (conversations, runs, traces)
        v
AgentLens workspace (Next.js, ours)  <---->  AgentLens API (FastAPI, ours)
                                                    |
                                          evaluation engine (built)
                                    ingest -> mask -> route -> judges
                                    -> evidence verification -> score
                                    -> coverage -> verdict
                                                    |
                                             PostgreSQL
                                    masked conversations, turns, runs,
                                    findings, citations, reviews, labels,
                                    calibrations, audit

Inputs: paste | upload TXT/CSV/JSON/JSONL/XLSX | bounded platform pull | MP4 adapter (Phase 11)
```

Hard boundaries:

- no writes to platform data;
- no dashboard, time series, drift, alerting, trace explorer, OTel/Prometheus emission;
- no active probes, test suites or fleet runs in Release 1;
- the workspace never computes a score, weight or verdict.

## 3. UI contract

The reference is `Maruti Suzuki Agentic AI Platform v1.2 1.html` at the repository root. The
Maruti Suzuki Arena retail design system is explicitly out of scope.

Tokens to copy exactly from the reference:

| Token | Value |
| --- | --- |
| Background | `#071E20`, `#081818` |
| Deep / surface | `#0C3335` |
| Primary teal | `#2B8379` |
| Amber accent | `#F2CB8A` |
| Mint text | `#EAF6F2` |
| Alert | `#FF7468` |
| Muted | `#9CA3AF` |
| Lines | `#315455`, `#2E7A78` |
| Paper (light panels) | `#F6FBF9`, ink `#0C3335` |
| Fonts | Bricolage Grotesque (headings/UI), Inter (data/tables) |
| Radius | 16 / 20 / 24 px; buttons 54 px (42 px small); pills 30 px |
| Body | 17 px / 1.5; H1 60 px / 300 / -0.04em |
| Glass | `linear-gradient(160deg, rgba(234,246,242,.12), rgba(234,246,242,.045))`, 1 px line, blur 14 |

Adopt: colours, type, glass panels, pills, buttons, the floating navigation rail, the agent detail
layout (art tile, name, job, "What you get", "Works with", permission rows), and the agent hue
system.

Do not adopt: the fixed 1600x900 `#stage` with `overflow:hidden` and page-level scaling. The
reference is a presentation prototype; a data console needs responsive layout and scrolling tables.
Keep the visual language, not the canvas.

### Agent identity

The checked-in manifest is `integrations/platform/agentlens.agent.json`:

```json
{
  "id": "agentlens",
  "name": "AgentLens",
  "category": "insights",
  "hue": 172,
  "short": "Judges every conversation. Cites the turn.",
  "job": "Reviews completed conversations against versioned rubrics, scores them with a panel of judges, verifies every citation and returns a verdict with coverage.",
  "makes": ["Scorecard", "Evidence report", "Calibration report"],
  "works_with": ["Platform conversations", "Uploaded files"],
  "permissions": [
    {"name": "Read platform conversations", "access": "read"},
    {"name": "Read platform runs and traces", "access": "read"},
    {"name": "Write evaluation records", "access": "write"},
    {"name": "Link back to the platform", "access": "read"}
  ],
  "idle": "Ready to evaluate a completed conversation",
  "approval": "Approve evaluation report",
  "entry": "/"
}
```

Hue 172 is the platform teal; category `insights`. Both are defaults and can be changed without
touching the engine. The reference prototype stores the same data in compact agent objects (`n`,
`short`, `m`, `h`, `cat`, `makes`, `sys`, `perms`, `idle`); the integration adapter maps the manifest
to the platform onboarding schema once that schema is confirmed.

### Page map

| # | Page | Endpoint(s) | Real in |
| --- | --- | --- | --- |
| 1 | Overview | `GET /v1/evaluations?limit=`, `GET /v1/summary` | Phase 9 |
| 2 | New evaluation | `GET /v1/profiles`, `POST /v1/evaluations`, `GET /v1/evaluations/{id}` | Phase 9 |
| 3 | Run result | `GET /v1/evaluations/{id}/report` | Phase 9 |
| 4 | Transcript and evidence | `GET /v1/evaluations/{id}/conversations/{cid}` | Phase 9 |
| 5 | Review queue | `GET /v1/reviews`, `POST /v1/reviews/{id}/label` | Phase 9 |
| 6 | History and compare | `GET /v1/evaluations`, `GET /v1/evaluations/{a}/diff/{b}` | Phase 9 |
| 7 | Profiles and metrics | `GET /v1/profiles`, `GET /v1/metrics` | Phase 9 |
| 8 | Admin | `GET /v1/admin/org`, `GET /v1/admin/audit` | Phase 9 |

Dropped from the old prototype and not built: Fleet Overview, Agent Catalogue, Investigation,
Root Causes, Test Suites, Roadmap, Design System, standalone Index page. The platform supplies the
catalogue and the trace views.

## 4. Data model additions

Current canonical model (`engine/src/agentlens/domain/conversation.py`): `Turn(index, role, text,
tool_name)` and `Conversation(conversation_id, turns, source_ref, agent_id, agent_version, intent,
metadata)`.

Add in Phase 6 (all optional, so existing text input is unaffected):

- `Conversation.source` — `paste | upload | platform`;
- `Conversation.platform_run_id`, `platform_trace_id` — join and deep link;
- typed `Capabilities` derived from present fields, not from the profile;
- optional `Turn.retrieved_context`, `Turn.tool_name`/tool payloads, `Turn.latency_ms`,
  `Turn.tokens`, `Conversation.feedback`, `Conversation.reference_answer`.

Add in Phase 6.5:

- `Turn.timestamp` — ISO-8601 from the source, never fabricated;
- mapping provenance in `Conversation.metadata` (`_mapping_profile`, `_mapping_version`,
  `_source_format`) until typed columns and an extraction-artifact table exist.

Add in Phase 11 (media only):

- `Turn.start_ms`, `Turn.end_ms` — media alignment and timestamped evidence;
- `Turn.media_ref` — audio/video object key for the cited range;
- `Turn.screen_text` — OCR text aligned to the turn (context, not speech).

Database tables (Phase 8), every one carrying `organization_id`: `organizations`, `source_connections`,
`conversations`, `turns`, `evaluation_runs`, `findings`, `citations`, `rejected_findings`, `reviews`,
`labels`, `calibrations`, `audit_log`.

## 5. Implementation phases

Estimates are working days for one developer; they exclude vendor wait time and label collection.

### Phase 0 — scope alignment (0.5 day) — done in this change

1. Add ADR 0006 and this plan.
2. Rewrite README around passive mode, the three inputs and the agent delivery shape.
3. Change `engine/pyproject.toml`: description, plain `uvicorn`, remove `pgvector`.
4. Change `infra/docker-compose.yml` to `postgres:16`.
5. Add the registration manifest at `integrations/platform/agentlens.agent.json`.
6. Mark the generated FR matrix as a legacy anchor list; amend ADR 0001 for the MP4 exception.

Exit: docs and config agree; `pytest`, `ruff`, `mypy` unchanged.

### Phase 5 — real judge (3-4 days)

Status: provider, settings, retry policy and call accounting implemented; recorded-transport tests and
a local HTTP smoke run pass. A live Azure `gpt-5.5` run passed: four judge calls, 16 of 16 findings
with verified citations, report recorded in `reports/live-one.json`. Live acceptance was repeated on
real data against `gpt-5.5` (`az-si-calltranscript-azureopenai-01`): 15 conversations and 60 judge
calls per run on `docs/Test_data_samples/ideal_interactions_oct13.xlsx` and
`frustrated_hindi_transcripts_sep1-3.xlsx`, 87-95% of findings with verified citations, no retries
when the endpoint kept up. Those runs also exposed three things now fixed: conversations are judged
with bounded concurrency (about 3.5x faster, same report), a grounding judge answers without a model
call when a conversation carries no retrieved context, and the verdict is INCONCLUSIVE when the share
of failed judge calls exceeds the profile's `max_judge_failure_pct` (5%). A Responses API provider
supports the private `gpt-5.6-sol` endpoint (`/openai/responses?api-version=...`); its live acceptance
is pending VDI network access, because that endpoint needs the private-link route. The public
`gpt-5.5` endpoint needs `AGENTLENS_MODEL_TRUST_ENV=0` on a laptop, because the corporate proxy
cannot resolve it.

1. Implement `ModelProvider` in `engine/src/agentlens/judges/provider_openai.py` for an
   OpenAI-compatible or Azure OpenAI endpoint, selected by environment.
2. Add settings: base URL, deployment, API version, key reference, timeout, retries, trust_env.
3. Record per call: model, deployment, prompt hash, tokens in/out, latency, outcome
   (`ok | invalid | provider`).
4. Wire `agentlens evaluate --judge llm`; fail closed with exit 2 when the endpoint is missing.
5. Tests use recorded responses; no network in CI. One manual smoke run on the 4-conversation sample.
6. Report evidence-valid rate, schema-valid rate and per-run tokens/latency/cost (`evidence`,
   `judge_calls`, `judge_usage`). Run-to-run score spread remains a `calibrate` figure.
7. Judge conversations with bounded concurrency (`--concurrency`, API `concurrency`, default 4) and
   keep the report byte-identical to a serial run.

Exit: a report with `judge != fake` and a non-zero evidence-valid rate; no score written by a model.
Verified against the live endpoint and a local HTTP stub.

### Phase 6 — input completeness and fixture inversion (4-5 days)

Status: done. Ingest carries optional source data through CSV, JSON and pasted text (retrieved
context, tool payload, latency, tokens, feedback, session timestamp, reference answer); a
present-but-malformed numeric cell rejects the row with a reason instead of silently dropping the
capability. `Capabilities.from_conversations` derives every flag from the fields it reads, so
RQ-04 is applicable exactly when a conversation carries context and "not assessable" with a reason
when it does not. The HTML-prototype fixtures are demoted to legacy content samples; the checked-in
batch under `tests/fixtures/generated` is produced by `agentlens fixtures --run <scenario>` (seed
2026), and a parity test re-derives each scenario's `expected_routing.json` through the engine.

1. Carry optional source data through ingest: retrieved context, tool calls, latency, token counts,
   feedback, timestamps, reference answer.
2. Derive `Capabilities` from those fields; route RQ-04 as assessable when context is present and
   still "not assessable, with a reason" when it is not.
3. Replace fixtures generated from the HTML prototype with engine-generated fixtures
   (`agentlens fixtures --run ...`).
4. Add a parity test: fixture capabilities equal `agentlens route` output for the same source.
5. Keep the old prototype fixtures only as legacy content samples.

Exit: no fixture claims a capability the engine cannot derive. This removes the current RQ-04
divergence before any UI exists.

### Phase 6.5 — input understanding and source profiles (implemented)

Status: done for the file path. The layer is deliberately split: decoders know formats, profiles
know shapes, and one deterministic mapper applies a profile to a `RawDocument`.

1. Content-based detection (`ingest/decode/detect.py`): magic bytes for PDF, OOXML, audio and
   archives; JSON/JSONL/CSV/text by structure. The suffix is only a hint.
2. Decoders (`ingest/decode/`): TXT, CSV/TSV, JSON, JSONL, XLSX, PDF text layer, DOCX paragraphs
   and tables. Audio is detected and refused with the exact reason; a scanned PDF is refused until
   OCR exists.
3. Versioned `SourceProfile` (`ingest/mapping/profile.py`): columns, JSON paths, role labels,
   grouping, ordering and a closed transform set. No profile can execute code.
4. Deterministic mapper (`ingest/mapping/engine.py`): table, JSON and speaker-line modes; it never
   invents a role or a timestamp and leaves validation to `build_result`.
5. Deterministic suggestion (`guess_profile`) plus model-assisted suggestion over a masked sample,
   with one validation-repair round. A model can propose a profile; code validates it and a human
   confirms it before a run.
6. `agentlens inspect` and `POST /api/inspect/file` return detection, extraction, suggestion,
   warnings and a preview. `ingest --source-profile` and `/api|/v1/uploads` accept a profile.
7. Provenance: `ImportResult` carries `profile_id`, `mapping_version`, `source_format` and
   warnings; each conversation records `_mapping_profile`, `_mapping_version`, `_source_format` in
   metadata. A future phase moves these to typed columns and an extraction artifact table.
8. Audio: a `TranscriptionProvider` seam (`ingest/transcribe.py`) reads `AGENTLENS_TRANSCRIBE_*`,
   requests `verbose_json` segments, carries `start_ms`/`end_ms` onto `Turn`, and maps a diarized
   transcript through the `segments` profile mode. Unconfigured audio and unlabelled transcripts fail
   closed. The live provider acceptance waits for a transcription deployment and the PII/consent
   decision.
9. Workbook shapes: XLSX decoding detects the header row above the data and keeps the sheet name;
   `SourceProfile.table` selects the named sheet. `guess_profile` picks the transcript sheet rather
   than the cover/index, and a `cell` mode splits a one-row-per-call transcript cell into turns.
10. `auto` is a fallback, not a forced override: the dispatcher tries the built-in adapter first
    (which is what parses the Maruti export correctly) and only uses the suggestion when the legacy
    result raises, is blocked, or is empty. The console, CLI, `/api` and `/v1` share that sequence.

Exit: a PDF, DOCX, odd-header CSV and nested JSON each produce a preview and a canonical
conversation; the canonical-CSV mapping is content-identical to the legacy adapter; tests cover
detection, mapping, suggestion and the API. Audio/OCR are blocked on a provider, not on code.

### Phase 7 — platform source adapter (5-8 days, blocked on vendor)

Status: the read-only seam is implemented at `engine/src/agentlens/api/platform.py`, backed by
`tests/fixtures/agents.json` and `tests/fixtures/platform_conversations.json`. It lists registry
agents, reports availability, and replays bounded recorded conversations for the console's third
input. No Platform call is made. The vendor adapter, service identity and incremental cursor remain
blocked on the data contract.

1. One adapter (`engine/src/agentlens/sources/platform.py`) with `list_agents`, `list_runs`,
   `get_run`, `get_events`, `get_conversation`, `checkpoint`.
2. Read-only service identity (Entra client credentials or equivalent), workspace scoping, rate
   limits, retries, timeouts.
3. One mapping module owns platform field names. Conversation text comes from
   `conversations.messages`; `trace_events` enriches steps, tool calls, retrieval and guardrails.
4. Handle the known `session_id` ambiguity explicitly: one field is the run ID, one is the chat
   session; never guess, store both under distinct names.
5. Incremental sync with a cursor; bounded window; checkpoint persisted per source.
6. Recorded payload fixtures for three bundles: chat with tools, retrieval with citations, workflow.
7. `agentlens pull --agent ... --since ... --until ...`; evaluation runs offline from the bundle.

Exit: at least 30 conversations pulled from a test workspace, evaluated offline, zero platform writes.

### Phase 8 — persistence and API (8-10 days)

Status: slices 1-2 done. PostgreSQL 17.11 runs natively on 5432 on this machine, so no container is
needed. The 13-table baseline schema and its Alembic migration exist
(`engine/src/agentlens/store`, `engine/alembic/versions`); `organization_id` is non-nullable on
every table and `evaluation_runs.run_key` is unique per organization. `GET /v1/health` reports the
database verdict.

The write path exists too: `store/ledger.py` records a finished report and its projection
(`run_conversations`, `findings`, `citations`, `rejected_findings`, `audit_log`) under
`(organization, run_key)`, returns the stored row instead of writing a second one, and records a
correction as a new run that names the run it supersedes. Eight PostgreSQL integration tests cover
it, including a full fake-judge evaluation stored and read back unchanged.

The API still serves runs from memory, which is what items 2-6 below have to change. One link is in
place: when a database is configured, `api/persistence.py` records each finished run and reloads the
newest `AGENTLENS_HYDRATE_LIMIT` runs at start-up, so the console shows history across restarts and a
storage failure is reported on the run (`persist_error`) instead of failing it.

The read half of item 3 exists on `/v1`: summary, run list, one run, its report, its roster and a
masked transcript with findings, all tenant-scoped and read-only (`engine/src/agentlens/api/v1.py`).
So does the write half: `POST /v1/evaluations` queues a run over pasted text or the sample, executes
it in a background thread, records it to the ledger and exposes the job at `/v1/jobs/{id}`, with an
`Idempotency-Key` returning the original job on a retry. `/v1/profiles` and `/v1/metrics` read the
packaged configuration.

Reviews are stored too: recording a report queues one review per rejected finding, the console's
queue reads it, and a decision is final � `POST /v1/reviews/{id}/label` writes a 0-4 rating with its
provenance, `/skip` records that no label will be given, and either is refused once a decision exists.
`labels.value` became `rating` plus `provenance` in migration `d143dd0510b1` so the database speaks
the same scale as `domain/labels.py` and ADR 0005.

Two runs can be compared: `pipeline/diff.py` computes the deltas and `/v1/evaluations/{a}/diff/{b}`
serves them, refusing (`409`, with reasons) when profile, judge or judge panel differ. The console has
a compare page at `#/compare/{a}/{b}`, fed by the same function through `/api`, so no score arithmetic
happens in the browser.

File upload on `/v1` is done (`POST /v1/uploads`, then `POST /v1/evaluations` with `source: upload`),
and so is bearer-token authentication: `AGENTLENS_API_TOKEN` guards every `/v1` route except
`/v1/health`, and unset means open for local development. The admin routes
(`/v1/admin/org`, `/v1/admin/audit`) and the generated OpenAPI types remain.

1. Plain PostgreSQL 16, Alembic baseline, `organization_id` on every table, audit log.
2. Content-addressed ledger as ADR 0003 specifies; corrections supersede, never mutate.
3. FastAPI app: upload, run, report, transcript, review, labels, calibration, profiles, metrics,
   admin; async jobs with status polling; idempotency keys; limits; error envelope.
4. OpenAPI schema; generate TypeScript types for the workspace.
5. Contract tests: the API payload equals the CLI JSON for the same run.
6. Structured logs with no personal data.

Exit: upload -> run -> result end to end; `alembic upgrade head`; API and CLI produce identical
payloads.

### Phase 9 — AgentLens workspace (10-15 days)

Status: the prototype console and in-memory API are implemented at `console/prototype` and
`engine/src/agentlens/api/app.py`, rebuilt on the platform shell — Discover card, agent summary,
guided run flow (purpose brief with an optional context file that is extracted, masked, kept in the
report and read by the ranking, judges and Ask AgentLens; Upload file / Paste text with Platform
pull faded to a Next-version tab while the read-only adapter stays wired; source preview with
metadata check and metric routing; one fixed Industry Benchmark with metrics grouped by dimension,
definitions, editable selection, per-metric weights and run-scoped user-defined metrics judged by
the live model on generic anchored 0-4 rubrics, and a local NLP judge fallback that scores offline
from grounded lexical and structural signals with verified citations when no endpoint is
configured), runs, run results with Recommendations and Ask AgentLens tabs, transcript evidence,
review queue, compare, benchmark and catalogue pages. The Next.js workspace, platform deep links
and Playwright checks remain.

1. Next.js app with the tokens and primitives from section 3; floating rail; agent shell.
2. Build the eight pages in the page map; render server values only.
3. Transcript evidence: highlight the verified quote, show rejected findings and the rejection
   reason, deep-link to the platform run/step.
4. Review queue: capture a human label with a reason code.
5. Playwright tests: visual tokens, keyboard navigation, contrast, and a guard that no score is
   computed in the browser.
6. Optional demo slice (1-2 days): a read-only HTML report renderer fed by `evaluate --out`, styled
   with the same tokens, without a database. Use only if a demo is needed before Phase 8.

Exit: core pages render engine data; no client-side scoring; accessibility checks pass.

### Phase 10 — human labels and calibration (5 days plus collection)

1. Select 30+ conversations, two reviewers, export/import labels.
2. Agree an explicit target kappa with the product owner.
3. Run `calibrate --judge llm` with `provenance: human`; record the gate decision in the UI.

Exit: a calibration report with human provenance that can pass or fail; no synthetic label can gate.

### Phase 11 — MP4 passive upload adapter (8-12 days)

1. Upload path above the current 10 MB limit: direct-to-blob or multipart, 30-minute cap, async job.
2. `ffprobe` validation: codec, duration, channels, sample rate, resolution, frame rate.
3. Audio: dual-channel mapping when present, otherwise diarization; word-level timestamps.
4. Visual: keyframes on scene change plus a fixed interval; OCR; deduplicate; align to turns.
5. Mask PII in transcript and OCR before storage or any model call.
6. Persist a timestamped conversation with `media_ref`; evidence cites turn plus time range.
7. Pilot with 1-2 sanitized files and manual verification of speaker mapping and OCR.
8. Add ADR 0007 for the media contract.

Exit: one MP4 produces transcript plus on-screen text, evaluates through the existing engine, and
every finding can be played back at its cited time.

Blocked on: mono/stereo answer, what the on-screen text actually is, tooling (Azure AI Speech and
Vision, Azure Video Indexer, or local Whisper/Tesseract), and PII/consent approval.

### Phase 12 — CI and hardening (2-3 days)

`ruff`, `mypy`, `pytest`, coverage gate, console build, dependency and secret scan, no PII in logs,
Playwright in CI.

Exit: green on every pull request.

## 6. Verification

Run from `D:\AgenLens`; engine paths are under `engine\`.

```powershell
D:\AgenLens\.venv\Scripts\python.exe -m pytest -o addopts="" -q
D:\AgenLens\.venv\Scripts\python.exe -m ruff check engine
D:\AgenLens\.venv\Scripts\python.exe -m mypy engine\src

D:\AgenLens\.venv\Scripts\agentlens.exe ingest tests\fixtures\golden\support_sample.csv
D:\AgenLens\.venv\Scripts\agentlens.exe route tests\fixtures\golden\support_sample.csv
D:\AgenLens\.venv\Scripts\agentlens.exe evaluate tests\fixtures\golden\support_sample.csv --out reports\support-run.json
```

Expected today: 472 passed, 32 PostgreSQL integration tests skipped without
`AGENTLENS_TEST_DATABASE_URL`; ruff and mypy clean; route reports 19 metrics in scope, 17 applicable,
2 not assessable (RQ-04 needs retrieved context, RS-03 needs active probes), 90% coverage; evaluate
is `INCONCLUSIVE` with the fake judge because the sample is 4 conversations.

Phase gates use the same commands plus:

- Phase 5: `agentlens evaluate --judge llm` produces a real report; no network in the test suite.
- Phase 8: `alembic upgrade head`; `uvicorn agentlens.api:app`; `/v1/health` returns 200.
- Phase 9: `npm run build`; `npx playwright test`; no score arithmetic in the browser bundle.
- Phase 11: a sample MP4 produces a transcript with timestamps and a masked conversation.

## 7. External dependencies

| Dependency | Blocks | Owner |
| --- | --- | --- |
| Vendor API contract, three sanitized payload bundles, field dictionary | Phase 7 | Platform team |
| Read-only service identity in a test workspace | Phase 7 | Platform team |
| Retention and masked-copy approval | Phase 7/8 | Data protection |
| Model endpoint and deployment (Azure OpenAI or compatible) | The live Phase 5 acceptance run; the adapter and tests are done | Platform/IT |
| Human labels, two reviewers, target kappa | Phase 10 | Product |
| MP4 sample, channel layout, OCR expectations | Phase 11 | Teammate |
| PostgreSQL server | Phase 8 | Resolved locally (17.11 on 5432); Jenkins still needs its own instance and credential |

## 8. Trade-offs

1. **Standalone workspace, platform look.** The platform is vendor-owned, so AgentLens cannot add
   pages to it. We build our own console with the same tokens and deep-link from the agent card.
   Rejected: modifying the vendor platform; embedding can be added later behind one route.
2. **Responsive console, not the fixed stage.** The 1600x900 scaled canvas suits a demo, not tables
   and transcripts. Rejected: copying `#stage`; we keep tokens and components instead.
3. **Real judge before console.** A beautiful view of unvalidated scores is worse than no view
   (ADR 0005). Rejected: building the UI first; the optional demo renderer covers the gap.
4. **Engine-generated fixtures.** The prototype is currently upstream of the engine, which produced
   the RQ-04 contradiction. Rejected: keeping HTML-extracted fixtures as the contract.
5. **One platform adapter, not a connector framework.** Rejected: the seven log-source options in
   the original architecture; they multiply untested integrations.
6. **MP4 as preprocessing, not a new mode.** The engine receives text with timestamps. Rejected:
   making the evaluation engine video-aware.
7. **Plain PostgreSQL.** No embeddings, clustering or semantic memory in Release 1. Rejected:
   pgvector and a vector store.
