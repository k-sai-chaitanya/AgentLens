"""AgentLens prototype API.

This is the Phase 9 prototype surface, not the Phase 8 persistence layer: runs live in memory, there is
no authentication, and restarting the process clears history. What is real: the engine runs end to end,
the report is the same document the CLI writes, and `judge=llm` calls the configured model through the
same provider as the CLI.

On first import the store is seeded with `reports/live-one.json` when that file exists, so the console
has one genuine model-backed run to open. The seeded run is marked `seeded` in the API.

Endpoints are under `/api`; the single-page console is served from `console/prototype`.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from agentlens import __version__
from agentlens.api import persistence
from agentlens.api.persistence import DEFAULT_HYDRATE_LIMIT, ENV_HYDRATE_LIMIT, Persister
from agentlens.api.platform import conversations as platform_conversations
from agentlens.api.platform import get_agent as platform_agent
from agentlens.api.platform import list_agents as list_platform_agents
from agentlens.api.runs import DEFAULT_WORKERS, SAMPLE, evaluate_conversations
from agentlens.api.runs import profiles as _profiles
from agentlens.api.uploads import (
    BINARY_SUFFIXES,
    UPLOAD_SUFFIXES,
    UploadedSource,
)
from agentlens.api.uploads import clear as clear_uploads
from agentlens.api.uploads import get as _upload
from agentlens.api.uploads import store as _store_upload
from agentlens.api.v1 import router as v1_router
from agentlens.domain.config import ConfigurationError, load_catalogue
from agentlens.domain.conversation import Conversation, Role
from agentlens.ingest import (
    ImportResult,
    IngestError,
    Limits,
    parse_csv,
    parse_text,
)
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.ingest.parse import inspect_document, parse_with_profile
from agentlens.judges.base import ModelProvider, ProviderError, ProviderUsage
from agentlens.judges.provider_openai import ModelSettings, provider_from_env
from agentlens.pipeline.diff import diff_reports
from agentlens.store import LedgerError, ReviewItem

LOGGER = logging.getLogger("agentlens.api")
ROOT = Path(__file__).resolve().parents[4]
STATIC = ROOT / "console" / "prototype"
MAX_CONVERSATIONS = 500


class EvaluationRequest(BaseModel):
    profile: str = "support"
    judge: Literal["fake", "llm"] = "fake"
    source: Literal["sample", "paste", "upload", "platform"] = "sample"
    text: str | None = Field(default=None, max_length=10_000_000)
    upload_id: str | None = Field(default=None, max_length=80)
    platform_agent_id: str | None = Field(default=None, max_length=80)
    platform_from: date | None = None
    platform_to: date | None = None
    max_conversations: int = Field(default=4, ge=1, le=MAX_CONVERSATIONS)
    concurrency: int = Field(default=DEFAULT_WORKERS, ge=1, le=16)


class InspectRequest(BaseModel):
    text: str = Field(default="", max_length=10_000_000)


class UploadRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    text: str = Field(default="", max_length=10_000_000)
    data_base64: str | None = Field(default=None, max_length=20_000_000)
    profile: str | None = Field(default=None, max_length=200)
    auto: bool = True


class InspectFileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    text: str = Field(default="", max_length=10_000_000)
    data_base64: str | None = Field(default=None, max_length=20_000_000)
    profile: str | None = Field(default=None, max_length=200)
    use_model: bool = False


class PlatformPreviewRequest(BaseModel):
    agent_id: str = Field(max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    max_conversations: int = Field(default=8, ge=1, le=MAX_CONVERSATIONS)


@dataclass
class Run:
    id: str
    status: str
    created_at: str
    profile: str
    judge: str
    source: str
    source_name: str | None = None
    agent_id: str | None = None
    agent_name: str | None = None
    agent_version: str | None = None
    sample_size: int = 0
    expected_calls: int = 0
    calls_made: int = 0
    report: dict[str, Any] | None = None
    masked: dict[str, MaskedConversation] = field(default_factory=dict)
    error: str | None = None
    seeded: bool = False
    persisted: bool = False
    persist_error: str | None = None

    def summary(self) -> dict[str, Any]:
        report = self.report or {}
        score = report.get("score") or {}
        verdict = report.get("verdict") or {}
        return {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "profile": self.profile,
            "judge": self.judge,
            "source": self.source,
            "source_name": self.source_name,
            "agent": (
                {
                    "id": self.agent_id,
                    "name": self.agent_name,
                    "version": self.agent_version,
                }
                if self.agent_id
                else None
            ),
            "sample_size": self.sample_size,
            "expected_calls": self.expected_calls,
            "calls_made": self.calls_made,
            "overall": score.get("overall"),
            "coverage": score.get("coverage_pct"),
            "verdict": verdict.get("verdict"),
            "critical_failures": report.get("critical_failures"),
            "evidence": report.get("evidence"),
            "judge_usage": report.get("judge_usage"),
            "error": self.error,
            "seeded": self.seeded,
            "persisted": self.persisted,
            "persist_error": self.persist_error,
        }


class RunStore:
    """An in-memory run list. Prototype only: no persistence, no multi-process support."""

    def __init__(self) -> None:
        self._runs: dict[str, Run] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._runs.clear()
            self._order.clear()

    def add(self, run: Run) -> None:
        with self._lock:
            self._runs[run.id] = run
            self._order.append(run.id)

    def get(self, run_id: str) -> Run | None:
        with self._lock:
            return self._runs.get(run_id)

    def list(self) -> list[Run]:
        with self._lock:
            return [self._runs[run_id] for run_id in reversed(self._order)]

    def update(self, run_id: str, **changes: object) -> None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                for key, value in changes.items():
                    setattr(run, key, value)

    def increment_calls(self, run_id: str) -> None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                run.calls_made += 1


class CountingProvider:
    """Counts logical calls so the prototype can show progress while the engine runs."""

    def __init__(self, inner: ModelProvider, on_call: Any) -> None:
        self._inner = inner
        self._on_call = on_call
        self.name = inner.name

    def complete(self, *, system: str, prompt: str) -> str:
        self._on_call()
        return self._inner.complete(system=system, prompt=prompt)

    def usage(self) -> ProviderUsage:
        return self._inner.usage()


STORE = RunStore()
REVIEWED: set[str] = set()
REVIEW_LOCK = threading.Lock()


def _import_stats(imported: ImportResult) -> dict[str, Any]:
    return {
        "conversations": imported.conversation_count,
        "turns": imported.turn_count,
        "excluded": len(imported.rejected),
        "invalid_pct": round(imported.invalid_ratio * 100, 1),
        "blocked": imported.blocked,
        "tool_traces": sum(
            1
            for conversation in imported.conversations
            if any(turn.role is Role.TOOL for turn in conversation.turns)
        ),
    }


def _as_paste_text(imported: ImportResult) -> str:
    labels = {Role.USER: "User", Role.ASSISTANT: "Assistant", Role.SYSTEM: "System"}
    blocks: list[str] = []
    for conversation in imported.conversations:
        lines = []
        for turn in conversation.turns:
            label = labels.get(turn.role) or f"Tool[{turn.tool_name or 'tool'}]"
            lines.append(f"{label}: {turn.text}")
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks)


def _platform_range_error(
    captured_at: str | None,
    start: date | None,
    end: date | None,
) -> str | None:
    if start is None and end is None:
        return None
    if not captured_at:
        return "this agent has no capture date; clear the date range"
    try:
        captured = datetime.fromisoformat(str(captured_at)).date()
    except ValueError:
        return "the recorded capture date is unreadable; clear the date range"
    if start is not None and captured < start:
        return f"the recording was captured on {captured.isoformat()}, before the selected From date"
    if end is not None and captured > end:
        return f"the recording was captured on {captured.isoformat()}, after the selected To date"
    return None


def _load_source(request: EvaluationRequest) -> list[Conversation]:
    if request.source == "upload":
        entry = _upload(request.upload_id)
        if entry is None:
            raise IngestError("upload a file before running an evaluation")
        if entry.blocked:
            raise IngestError("import blocked: more than 20% of records are invalid")
        conversations = list(entry.conversations[: request.max_conversations])
        if not conversations:
            raise IngestError("the uploaded file has no valid conversations")
        return conversations
    if request.source == "platform":
        if not request.platform_agent_id:
            raise IngestError("choose a platform agent before running an evaluation")
        agent = platform_agent(request.platform_agent_id)
        reason = _platform_range_error(agent["captured_at"], request.platform_from, request.platform_to)
        if reason:
            raise IngestError(reason)
        return platform_conversations(request.platform_agent_id, request.max_conversations)
    if request.source == "sample":
        if not SAMPLE.is_file():
            raise IngestError(f"sample dataset not found: {SAMPLE}")
        imported = parse_csv(
            SAMPLE.read_text(encoding="utf-8"),
            source_ref=SAMPLE.name,
        )
    else:
        if not (request.text or "").strip():
            raise IngestError("paste a conversation before running an evaluation")
        imported = parse_text(
            request.text or "",
            source_ref="paste",
        )
    if imported.blocked:
        raise IngestError("import blocked: more than 20% of records are invalid")
    if not imported.conversations:
        raise IngestError("no valid conversations in the source")
    return list(imported.conversations[: request.max_conversations])


def _execute(run_id: str, request: EvaluationRequest, provider: ModelProvider | None) -> None:
    try:
        STORE.update(run_id, status="running")
        conversations = _load_source(request)
        STORE.update(run_id, sample_size=len(conversations))

        masked = {conversation.conversation_id: mask(conversation) for conversation in conversations}
        STORE.update(run_id, masked=masked)

        usable = (
            CountingProvider(provider, lambda: STORE.increment_calls(run_id))
            if provider is not None
            else None
        )
        report = evaluate_conversations(
            conversations,
            profile_id=request.profile,
            judge_name=request.judge,
            provider=usable,
            on_routing=lambda expected: STORE.update(run_id, expected_calls=expected),
            workers=request.concurrency,
        )
        payload = report.to_dict()
        STORE.update(run_id, status="done", report=payload)
        _persist(run_id, payload, conversations)
    except (ConfigurationError, IngestError, ValueError) as exc:
        STORE.update(run_id, status="error", error=str(exc))
    except Exception as exc:
        LOGGER.exception("evaluation run %s failed", run_id)
        STORE.update(run_id, status="error", error=f"{type(exc).__name__}: {exc}")


def _create_run(request: EvaluationRequest) -> Run:
    profiles = _profiles()
    if request.profile not in profiles:
        raise ConfigurationError(
            f"unknown profile {request.profile!r}; choose from {', '.join(sorted(profiles))}"
        )
    if request.source == "paste" and not (request.text or "").strip():
        raise ConfigurationError("paste a conversation before running an evaluation")

    upload: UploadedSource | None = None
    if request.source == "upload":
        upload = _upload(request.upload_id)
        if upload is None:
            raise ConfigurationError("upload a file before running an evaluation")
        if upload.blocked:
            raise ConfigurationError("import blocked: more than 20% of records are invalid")
        if not upload.conversations:
            raise ConfigurationError("the uploaded file has no valid conversations")

    agent: dict[str, Any] | None = None
    if request.source == "platform":
        try:
            agent = platform_agent(request.platform_agent_id)
        except IngestError as exc:
            raise ConfigurationError(str(exc)) from exc
        if agent["status"] != "ready":
            raise ConfigurationError(f"{agent['name']} is not available: {agent['reason']}")
        reason = _platform_range_error(agent["captured_at"], request.platform_from, request.platform_to)
        if reason:
            raise ConfigurationError(reason)

    provider: ModelProvider | None = None
    if request.judge == "llm":
        provider = provider_from_env()

    run = Run(
        id="run-" + uuid.uuid4().hex[:10],
        status="queued",
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        profile=request.profile,
        judge=request.judge,
        source=request.source,
        source_name=upload.name if upload else None,
        agent_id=str(agent["id"]) if agent else None,
        agent_name=str(agent["name"]) if agent else None,
        agent_version=str(agent["version"]) if agent else None,
    )
    STORE.add(run)
    thread = threading.Thread(
        target=_execute,
        args=(run.id, request, provider),
        name=f"agentlens-{run.id}",
        daemon=True,
    )
    thread.start()
    return run


def _conversation(run: Run, conversation_id: str) -> dict[str, Any]:
    report = run.report or {}
    entry = next(
        (
            item
            for item in report.get("conversations", [])
            if item.get("conversation_id") == conversation_id
        ),
        None,
    )
    masked = run.masked.get(conversation_id)
    if entry is None or masked is None:
        raise HTTPException(status_code=404, detail="conversation not found in this run")
    return {
        "conversation_id": conversation_id,
        "score": entry.get("score"),
        "turns": [
            {
                "index": turn.index,
                "role": turn.role,
                "analysis_text": turn.analysis_text,
                "display_text": turn.display_text,
            }
            for turn in masked.turns
        ],
        "findings": entry.get("findings", []),
        "rejected": entry.get("rejected", []),
        "not_assessable": entry.get("not_assessable", []),
    }


def _stored_reviews(persister: Persister, include_reviewed: bool) -> list[dict[str, Any]]:
    """The console's review shape, read from the ledger."""
    try:
        items = persister.reviews(include_decided=include_reviewed)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail=f"review queue unavailable: {exc}") from exc
    return [_review_document(item) for item in items]


def _review_document(item: ReviewItem) -> dict[str, Any]:
    return {
        "id": str(item.review_id),
        "run_id": "db-" + item.run_key,
        "conversation_id": item.conversation_id,
        "metric_id": item.metric_id,
        "raw": item.raw,
        "confidence": item.confidence,
        "rationale": item.rationale or "",
        "reason": item.reason,
        "evidence_verified": item.evidence_verified,
        "created_at": item.created_at.isoformat(timespec="seconds"),
        "reviewed": item.status != "open",
        "status": item.status,
        "rating": item.rating,
    }


def _reviews(include_reviewed: bool = False) -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = []
    with REVIEW_LOCK:
        reviewed = set(REVIEWED)
    for run in STORE.list():
        report = run.report
        if run.status != "done" or report is None:
            continue
        for conversation in report.get("conversations", []):
            for finding in conversation.get("rejected", []):
                review_id = (
                    f"{run.id}:{conversation['conversation_id']}:{finding['metric_id']}"
                )
                if not include_reviewed and review_id in reviewed:
                    continue
                reason = next(
                    (
                        citation["reason"]
                        for citation in finding.get("citations", [])
                        if not citation.get("verified")
                    ),
                    "superseded by a deterministic finding"
                    if finding.get("evidence_verified")
                    else "no verified citation",
                )
                reviews.append(
                    {
                        "id": review_id,
                        "run_id": run.id,
                        "conversation_id": conversation["conversation_id"],
                        "metric_id": finding["metric_id"],
                        "raw": finding.get("raw"),
                        "confidence": finding.get("confidence"),
                        "rationale": finding.get("rationale"),
                        "reason": reason,
                        "evidence_verified": finding.get("evidence_verified"),
                        "created_at": run.created_at,
                        "reviewed": review_id in reviewed,
                    }
                )
    return reviews


def _seed_demo_run() -> None:
    """Load a recorded, model-backed run so the console opens with something real to inspect."""
    path = ROOT / "reports" / "live-one.json"
    if not path.is_file() or not SAMPLE.is_file():
        return
    try:
        report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        imported = parse_csv(
            SAMPLE.read_text(encoding="utf-8"),
            source_ref=SAMPLE.name,
            limits=Limits(max_conversations=MAX_CONVERSATIONS),
        )
    except (OSError, ValueError, IngestError):
        LOGGER.warning("could not seed the demo run from %s", path, exc_info=True)
        return

    wanted = {
        str(item.get("conversation_id"))
        for item in report.get("conversations", [])
        if isinstance(item, dict)
    }
    masked = {
        conversation.conversation_id: mask(conversation)
        for conversation in imported.conversations
        if conversation.conversation_id in wanted
    }
    if not masked:
        return

    profile = report.get("profile")
    profile_id = str(profile.get("id")) if isinstance(profile, dict) else "support"
    judge = report.get("judge")
    judge_name = str(judge.get("name")) if isinstance(judge, dict) else "llm"
    usage = report.get("judge_usage")
    calls = int(usage.get("calls") or 0) if isinstance(usage, dict) else 0
    STORE.add(
        Run(
            id="run-live-demo",
            status="done",
            created_at=str(report.get("created_at") or datetime.now(UTC).isoformat(timespec="seconds")),
            profile=profile_id,
            judge=judge_name,
            source="sample",
            sample_size=len(wanted),
            expected_calls=calls,
            calls_made=calls,
            report=report,
            masked=masked,
            seeded=True,
        )
    )


HYDRATED_RUNS = 0


def _hydrate_limit() -> int:
    raw = (os.environ.get(ENV_HYDRATE_LIMIT) or "").strip()
    if not raw:
        return DEFAULT_HYDRATE_LIMIT
    try:
        return max(1, int(raw))
    except ValueError:
        LOGGER.warning("ignoring %s=%r: not a number", ENV_HYDRATE_LIMIT, raw)
        return DEFAULT_HYDRATE_LIMIT


def _hydrate_from_ledger(persister: Persister) -> int:
    """Reload recent runs so a restart does not look like a fresh install."""
    try:
        stored = persister.recent(_hydrate_limit())
    except SQLAlchemyError as exc:
        LOGGER.warning("could not load stored runs: %s", exc)
        return 0

    added = 0
    for item in reversed(stored):
        run_id = "db-" + item.run_key
        if STORE.get(run_id) is not None:
            continue
        report = item.report
        profile_raw = report.get("profile")
        profile: dict[str, Any] = profile_raw if isinstance(profile_raw, dict) else {}
        judge_raw = report.get("judge")
        judge: dict[str, Any] = judge_raw if isinstance(judge_raw, dict) else {}
        usage_raw = report.get("judge_usage")
        usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
        calls = int(usage.get("calls") or 0)
        STORE.add(
            Run(
                id=run_id,
                status="done",
                created_at=item.created_at or datetime.now(UTC).isoformat(timespec="seconds"),
                profile=str(profile.get("id") or "support"),
                judge=str(judge.get("name") or "llm"),
                source="stored",
                sample_size=len(item.conversations) or int(report.get("sample_size") or 0),
                expected_calls=calls,
                calls_made=calls,
                report=report,
                masked={
                    conversation.conversation_id: mask(conversation)
                    for conversation in item.conversations
                },
                persisted=True,
            )
        )
        added += 1
    if added:
        LOGGER.info("loaded %d stored run(s) from the ledger", added)
    return added


def _persist(run_id: str, payload: dict[str, Any], conversations: list[Conversation]) -> None:
    """Write a finished run to the ledger. A storage failure is reported on the run, not hidden."""
    persister = persistence.current()
    if persister is None:
        return
    try:
        persister.record(payload, conversations)
    except (SQLAlchemyError, LookupError, ValueError) as exc:
        LOGGER.warning("run %s was not recorded: %s", run_id, exc)
        STORE.update(run_id, persist_error=f"{type(exc).__name__}: {exc}")
        return
    STORE.update(run_id, persisted=True)


persistence.configure()
_hydrated_persister = persistence.current()
if _hydrated_persister is not None:
    HYDRATED_RUNS = _hydrate_from_ledger(_hydrated_persister)

if not STORE.list():
    _seed_demo_run()

app = FastAPI(title="AgentLens prototype", version=__version__)
app.include_router(v1_router)

if STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    target = STATIC / "index.html"
    if not target.is_file():
        raise HTTPException(status_code=500, detail=f"console not found: {target}")
    return FileResponse(target)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/system")
def system() -> dict[str, Any]:
    """What the console needs to describe this deployment: version, ledger and run population."""
    persister = persistence.current()
    ledger: dict[str, Any] = {
        "configured": persister is not None,
        "error": persistence.current_error(),
        "organization": None,
        "stored_runs": 0,
        "database": None,
    }
    if persister is not None:
        try:
            ledger.update(persister.status())
        except SQLAlchemyError as exc:
            ledger["error"] = f"{type(exc).__name__}: {exc}"
    return {
        "version": __version__,
        "ledger": ledger,
        "session_runs": len(STORE.list()),
        "hydrated_runs": HYDRATED_RUNS,
    }


@app.get("/api/config")
def config() -> dict[str, Any]:
    try:
        settings = ModelSettings.from_env()
    except ConfigurationError as exc:
        return {"configured": False, "error": str(exc)}
    api = (
        "responses"
        if "/openai/responses" in settings.base_url
        or (os.environ.get("AGENTLENS_MODEL_API") or "chat").strip().lower() == "responses"
        else "chat"
    )
    return {
        "configured": True,
        "kind": settings.kind,
        "api": api,
        "deployment": settings.deployment,
        "token_param": settings.token_param,
        "max_tokens": settings.max_tokens,
        "json_mode": settings.json_mode,
        "trust_env": settings.trust_env,
    }


@app.post("/api/model/test")
def test_model() -> dict[str, Any]:
    """Make one tiny call so 'configured' can be distinguished from 'reachable'.

    This is deliberately a POST: it spends a model call and must never run on a page load.
    """
    try:
        provider = provider_from_env()
    except ConfigurationError as exc:
        return {"ok": False, "error": str(exc)}
    started = time.perf_counter()
    try:
        sample = provider.complete(
            system="You are a connectivity probe. Reply with JSON only.",
            prompt='Return {"ok": true, "probe": "agentlens"}',
        )
    except ProviderError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }
    return {
        "ok": True,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "sample": sample[:200],
        "usage": provider.usage().to_dict(),
    }


@app.get("/api/profiles")
def profiles() -> list[dict[str, Any]]:
    catalogue = load_catalogue()
    result: list[dict[str, Any]] = []
    for profile in _profiles().values():
        result.append(
            {
                "id": profile.id,
                "name": profile.name,
                "version": profile.version,
                "description": profile.description,
                "threshold": profile.threshold,
                "min_coverage": profile.min_coverage,
                "min_sample": profile.min_sample,
                "metrics": len(profile.metrics),
                "dimensions": sorted({catalogue.require(item).dimension.value for item in profile.metrics}),
            }
        )
    return result


@app.get("/api/metrics")
def metrics() -> list[dict[str, Any]]:
    catalogue = load_catalogue()
    return [
        {
            "id": metric.id,
            "name": metric.name,
            "dimension": metric.dimension.value,
            "method": metric.method,
            "tier": metric.tier,
            "critical": metric.critical,
            "kpi_only": metric.kpi_only,
            "requires": list(metric.requires),
        }
        for metric in sorted(catalogue.metrics.values(), key=lambda item: item.id)
    ]


@app.get("/api/evaluations")
def evaluations() -> list[dict[str, Any]]:
    return [run.summary() for run in STORE.list()]


@app.get("/api/platform/agents")
def platform_registry() -> list[dict[str, Any]]:
    """Agents visible in the Platform registry, with recorded-conversation availability."""
    return list_platform_agents()


@app.get("/api/sample")
def sample_source() -> dict[str, Any]:
    """The golden sample, rendered once as paste text so the console can load it into the editor."""
    if not SAMPLE.is_file():
        raise HTTPException(status_code=500, detail=f"sample dataset not found: {SAMPLE}")
    imported = parse_csv(SAMPLE.read_text(encoding="utf-8"), source_ref=SAMPLE.name)
    return {
        "name": SAMPLE.name,
        "text": _as_paste_text(imported),
        **_import_stats(imported),
    }


@app.post("/api/inspect")
def inspect_paste(request: InspectRequest) -> dict[str, Any]:
    """Run the real paste parser without starting a run, for the live detection panel."""
    if not request.text.strip():
        return {
            "conversations": 0,
            "turns": 0,
            "excluded": 0,
            "invalid_pct": 0.0,
            "blocked": False,
            "tool_traces": 0,
        }
    try:
        imported = parse_text(request.text, source_ref="paste")
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _import_stats(imported)


@app.post("/api/uploads", status_code=201)
def create_upload(request: UploadRequest) -> dict[str, Any]:
    """Parse an uploaded document and keep it for the Validate and Start steps."""
    suffix = Path(request.name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"{suffix or 'this file type'} files are not accepted. "
                "Upload TXT, CSV, JSON, JSONL or XLSX."
            ),
        )
    data: bytes | None = None
    if suffix in BINARY_SUFFIXES:
        if not request.data_base64:
            raise HTTPException(
                status_code=400,
                detail=f"send {suffix} files as base64 data, not text",
            )
        try:
            data = base64.b64decode(request.data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="the uploaded file is not valid base64") from exc
    try:
        entry = _store_upload(request.name, request.text, data, request.profile, request.auto)
    except (IngestError, ConfigurationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return entry.summary()


@app.post("/api/inspect/file")
def inspect_file(request: InspectFileRequest) -> dict[str, Any]:
    """Detect, extract and preview a file: the 'understand this input' step before a run."""
    suffix = Path(request.name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"{suffix or 'this file type'} files are not accepted. "
                "Upload TXT, CSV, JSON, JSONL, XLSX, PDF, DOCX or audio."
            ),
        )
    data: bytes | None = None
    if request.data_base64:
        try:
            data = base64.b64decode(request.data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="the uploaded file is not valid base64") from exc
    if suffix in BINARY_SUFFIXES and data is None:
        raise HTTPException(status_code=400, detail=f"send {suffix} files as base64 data, not text")

    try:
        if request.profile is not None:
            imported = parse_with_profile(
                name=request.name,
                profile=request.profile,
                text=request.text,
                data=data,
            )
            return {
                **_import_stats(imported),
                "detected": {"format": imported.source_format},
                "profile_id": imported.profile_id,
                "mapping_version": imported.mapping_version,
                "warnings": list(imported.warnings),
            }
        provider = provider_from_env() if request.use_model else None
        inspection = inspect_document(
            name=request.name,
            text=request.text,
            data=data,
            provider=provider,
            use_model=request.use_model,
        )
    except (IngestError, ConfigurationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return inspection.to_dict()


@app.post("/api/uploads/sample", status_code=201)
def create_sample_upload() -> dict[str, Any]:
    """Load the golden sample through the same upload path the console uses for a file."""
    if not SAMPLE.is_file():
        raise HTTPException(status_code=500, detail=f"sample dataset not found: {SAMPLE}")
    try:
        entry = _store_upload(SAMPLE.name, SAMPLE.read_text(encoding="utf-8"))
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return entry.summary()


@app.post("/api/platform/preview")
def preview_platform(request: PlatformPreviewRequest) -> dict[str, Any]:
    """Report what the adapter test double can replay for one agent and date range."""
    try:
        agent = platform_agent(request.agent_id)
        if agent["status"] != "ready":
            raise IngestError(f"{agent['name']} is not available: {agent['reason']}")
        if request.start_date and request.end_date and request.start_date > request.end_date:
            raise IngestError("From date must be on or before To date")
        reason = _platform_range_error(agent["captured_at"], request.start_date, request.end_date)
        if reason:
            return {
                "agent": agent,
                "conversations": 0,
                "turns": 0,
                "excluded": 0,
                "invalid_pct": 0.0,
                "blocked": False,
                "tool_traces": 0,
                "captured_at": agent["captured_at"],
                "reason": reason,
            }
        conversations = platform_conversations(request.agent_id, request.max_conversations)
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "agent": agent,
        "conversations": len(conversations),
        "turns": sum(len(conversation.turns) for conversation in conversations),
        "excluded": 0,
        "invalid_pct": 0.0,
        "blocked": False,
        "tool_traces": sum(
            1
            for conversation in conversations
            if any(turn.role is Role.TOOL for turn in conversation.turns)
        ),
        "captured_at": agent["captured_at"],
        "reason": None,
    }


@app.post("/api/evaluations", status_code=202)
def create_evaluation(request: EvaluationRequest) -> dict[str, Any]:
    try:
        run = _create_run(request)
    except (ConfigurationError, IngestError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return run.summary()


@app.get("/api/evaluations/{run_id}")
def evaluation(run_id: str) -> dict[str, Any]:
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run.summary()


@app.get("/api/evaluations/{run_id}/report")
def evaluation_report(run_id: str) -> dict[str, Any]:
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.status != "done" or run.report is None:
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    return run.report


@app.get("/api/evaluations/{run_id}/conversations")
def conversations(run_id: str) -> list[dict[str, Any]]:
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.report is None:
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    result: list[dict[str, Any]] = []
    for entry in run.report.get("conversations", []):
        conversation_id = entry["conversation_id"]
        masked = run.masked.get(conversation_id)
        result.append(
            {
                "conversation_id": conversation_id,
                "score": entry.get("score"),
                "turns": len(masked.turns) if masked is not None else 0,
                "findings": len(entry.get("findings", [])),
                "rejected": len(entry.get("rejected", [])),
            }
        )
    return result


@app.get("/api/evaluations/{run_id}/conversations/{conversation_id}")
def conversation(run_id: str, conversation_id: str) -> dict[str, Any]:
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.report is None:
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    return _conversation(run, conversation_id)


@app.get("/api/evaluations/{before_id}/diff/{after_id}")
def diff_runs(before_id: str, after_id: str) -> dict[str, Any]:
    """What changed between two runs, computed on the server so the browser never does the maths."""
    before = STORE.get(before_id)
    after = STORE.get(after_id)
    if before is None or after is None:
        raise HTTPException(status_code=404, detail="run not found")
    if before.report is None or after.report is None:
        raise HTTPException(status_code=409, detail="both runs must be finished")
    payload = diff_reports(before.report, after.report)
    if not payload["comparable"]:
        raise HTTPException(
            status_code=409,
            detail={"message": "runs are not comparable", "reasons": payload["reasons"]},
        )
    return payload


@app.get("/api/reviews")
def reviews(include_reviewed: bool = False) -> list[dict[str, Any]]:
    """The queue the console renders. Stored reviews when a ledger exists, in-memory ones otherwise."""
    persister = persistence.current()
    if persister is not None:
        return _stored_reviews(persister, include_reviewed)
    return _reviews(include_reviewed=include_reviewed)


@app.post("/api/reviews/{review_id}/reviewed")
def mark_reviewed(review_id: str) -> dict[str, Any]:
    """A stored review is skipped, which is a decision and is recorded as one."""
    persister = persistence.current()
    if persister is not None:
        try:
            decision = persister.skip(uuid.UUID(review_id), reviewer="console", note=None)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="review not found") from exc
        except LedgerError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:  # a malformed id cannot name a review
            raise HTTPException(status_code=404, detail="review not found") from exc
        return {"id": review_id, "reviewed": True, "status": decision.status}

    known = {item["id"] for item in _reviews(include_reviewed=True)}
    if review_id not in known:
        raise HTTPException(status_code=404, detail="review not found")
    with REVIEW_LOCK:
        REVIEWED.add(review_id)
    return {"id": review_id, "reviewed": True, "status": "skipped"}


@app.post("/api/reset")
def reset() -> dict[str, bool]:
    """Clear the in-memory store. Prototype convenience, not a production endpoint.

    Recorded runs are untouched: the ledger is append-only, so a reset hides history from this
    process until it restarts, and never deletes a stored report.
    """
    STORE.reset()
    with REVIEW_LOCK:
        REVIEWED.clear()
    clear_uploads()
    return {"reset": True}

