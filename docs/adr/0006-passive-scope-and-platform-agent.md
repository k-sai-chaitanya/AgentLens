# ADR 0006 — Passive evaluation only, delivered as an agent in the platform

Status: accepted (2026-11-19)

Supersedes, for Release 1: the Observe pillar, the seven log-source options, the Investigator, the
semantic-memory layer and the standalone observability console described in the original solution
architecture. Does not change ADRs 0001-0005; it narrows their scope.

## Context

The Agentic AI Platform is vendor-built and already provides run history, trace APIs, an
observability dashboard, guardrails and structured telemetry. Rebuilding any of that inside
AgentLens duplicates a system of record we do not own and adds a large surface we would have to
operate.

At the same time the product direction is confirmed: AgentLens is a named agent in the Maruti
Suzuki Agentic AI Platform, with its own agent card and workspace, and its input is passive —
completed conversations only.

The Maruti Suzuki Arena retail design system is a separate brand system and is not the design
source for this agent. The reference is `Maruti Suzuki Agentic AI Platform v1.2 1.html`.

## Decision

1. **Passive only.** Every input is a completed conversation: pasted text, an uploaded file
   (TXT/CSV/JSON/JSONL), or a bounded read-only pull from the platform. There are no active probes,
   no live traffic, no schedulers, no online monitoring and no test-suite runs in Release 1.
2. **Observe is removed as a product pillar.** AgentLens does not build dashboards, time series,
   drift detection, alerting, a trace explorer, fleet monitoring, OpenTelemetry emission or
   Prometheus metrics. It stores the evaluation result, the verified evidence and a deep link to the
   platform run/step view.
3. **One platform adapter, not a connector framework.** A single read-only `PlatformSource`
   (`list_agents`, `list_runs`, `get_run`, `get_events`, `get_conversation`, `checkpoint`) consumes
   the authenticated platform API. Conversation text comes from the conversation records; traces
   enrich steps, tool calls, retrieval context and guardrail decisions.
4. **AgentLens is the system of record for its own evaluation copy.** Because platform retention is
   unverified and one conversation path is in memory, AgentLens persists the normalized, masked
   conversation and the evaluation record under ADR 0003. It never writes platform data.
5. **No vector layer.** Embeddings, semantic memory, knowledge packs, clustering and `pgvector` are
   dropped. PostgreSQL with the content-addressed ledger is sufficient for static rubrics.
6. **Delivery shape.** AgentLens is an agent in the platform: an agent card and detail page with a
   read-only permission grant, opening the AgentLens workspace. The workspace is our application,
   styled with the platform prototype's tokens because the platform is vendor-owned. The Arena
   retail design system is out of scope.
7. **The engine remains text-first.** MP4 voice-agent recordings are accepted only through a
   preprocessing adapter that produces a timestamped text conversation plus optional on-screen text.
   The evaluation engine does not become video-aware. This is a later phase, not a Release 1
   prerequisite.
8. **The console renders, it does not compute.** Scores, weights, coverage and verdicts come from
   the API. No arithmetic on a score happens in the browser.

## Consequences

- The README, package description, database image and deployment story describe an evaluation
  workbench, not an observability engine.
- The console shrinks from 13 prototype routes to eight workspace pages; the platform supplies the
  catalogue and trace views.
- The vendor data contract becomes the critical path for the platform pull: endpoints, field
  dictionary, coverage matrix, retention and a read-only service identity.
- MP4 work is a separate workstream with its own approvals and a preprocessing boundary. It cannot
  be folded into the text ingest without violating ADR 0001's reason for existing.
- Until a real model endpoint and human labels exist, every published score remains unvalidated and
  the calibration gate cannot pass. That is the correct state, not a defect.
