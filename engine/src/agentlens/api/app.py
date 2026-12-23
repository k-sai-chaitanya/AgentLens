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
import math
import os
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response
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
from agentlens.api.runs import (
    DEFAULT_WORKERS,
    SAMPLE,
    benchmark_metric_ids,
    evaluate_conversations,
    profile_with_metrics,
)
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
from agentlens.domain.config import (
    ConfigurationError,
    load_baseline,
    load_catalogue,
)
from agentlens.domain.conversation import Conversation, Role
from agentlens.domain.custom import CustomMetric, extend_catalogue, parse_custom_metrics
from agentlens.domain.metrics import DIMENSION_LABELS
from agentlens.ingest import (
    ImportResult,
    IngestError,
    Limits,
    parse_csv,
    parse_text,
)
from agentlens.ingest.decode import decode_document
from agentlens.ingest.decode.text_decoder import decode_text
from agentlens.ingest.mask import MaskedConversation, mask, mask_text
from agentlens.ingest.parse import inspect_document, parse_with_profile
from agentlens.judges.base import ModelProvider, ProviderError, ProviderUsage
from agentlens.judges.provider_openai import ModelSettings, provider_from_env
from agentlens.pipeline.assistant import answer_question, build_context
from agentlens.pipeline.diff import diff_reports
from agentlens.pipeline.evaluate import normalise_weights
from agentlens.pipeline.recommend import build_recommendations
from agentlens.pipeline.router import Capabilities, Mode, Status, route
from agentlens.pipeline.selection import select_conversations
from agentlens.store import LedgerError, ReviewItem

LOGGER = logging.getLogger("agentlens.api")
ROOT = Path(__file__).resolve().parents[4]
STATIC = ROOT / "console" / "prototype"
MAX_CONVERSATIONS = 500
#: Context files attached to the brief. Text documents are read client-side as UTF-8; PDF and DOCX
#: arrive as base64 and go through the same decoders the conversation uploads use.
CONTEXT_SUFFIXES = {".pdf", ".docx", ".txt", ".md", ".markdown"}
BINARY_CONTEXT_SUFFIXES = {".pdf", ".docx"}
#: The stored/extracted context is bounded so a large PDF cannot bloat the run record.
CONTEXT_MAX_CHARS = 40_000


class ContextFileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    text: str = Field(default="", max_length=10_000_000)
    data_base64: str | None = Field(default=None, max_length=20_000_000)


class CustomMetricRequest(BaseModel):
    """A user-defined metric scoped to one run (judged by the live model on the 0-4 scale)."""

    id: str = Field(min_length=4, max_length=24)
    name: str = Field(min_length=1, max_length=120)
    dimension: Literal["BO", "RQ", "UX", "RS", "AE"]
    definition: str = Field(min_length=1, max_length=1000)


class EvaluationRequest(BaseModel):
    profile: str = "support"
    judge: Literal["fake", "llm", "nlp"] = "fake"
    source: Literal["sample", "paste", "upload", "platform"] = "sample"
    text: str | None = Field(default=None, max_length=10_000_000)
    upload_id: str | None = Field(default=None, max_length=80)
    platform_agent_id: str | None = Field(default=None, max_length=80)
    platform_from: date | None = None
    platform_to: date | None = None
    max_conversations: int = Field(default=4, ge=1, le=MAX_CONVERSATIONS)
    concurrency: int = Field(default=DEFAULT_WORKERS, ge=1, le=16)
    # Guided-flow preferences. All optional, so every caller that predates them is unchanged.
    purpose: str | None = Field(default=None, max_length=2000)
    context: str | None = Field(default=None, max_length=CONTEXT_MAX_CHARS)
    context_name: str | None = Field(default=None, max_length=255)
    search_mode: Literal["all", "relevant"] = "all"
    metric_ids: list[str] | None = Field(default=None, max_length=64)
    weights: dict[str, float] | None = None
    custom_metrics: list[CustomMetricRequest] | None = Field(default=None, max_length=20)


class SourcePreviewRequest(BaseModel):
    """What the run would read and which metrics can be judged, before anything runs."""

    source: Literal["upload", "paste", "platform", "sample"] = "upload"
    upload_id: str | None = Field(default=None, max_length=80)
    text: str | None = Field(default=None, max_length=10_000_000)
    platform_agent_id: str | None = Field(default=None, max_length=80)
    platform_from: date | None = None
    platform_to: date | None = None
    purpose: str | None = Field(default=None, max_length=2000)
    context: str | None = Field(default=None, max_length=CONTEXT_MAX_CHARS)
    context_name: str | None = Field(default=None, max_length=255)
    search_mode: Literal["all", "relevant"] = "all"
    max_conversations: int = Field(default=4, ge=1, le=MAX_CONVERSATIONS)
    profile: str = "support"
    metric_ids: list[str] | None = Field(default=None, max_length=64)
    custom_metrics: list[CustomMetricRequest] | None = Field(default=None, max_length=20)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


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
    purpose: str | None = None
    context_name: str | None = None
    context_text: str | None = None
    search_mode: str = "all"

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
            "purpose": self.purpose,
            "context": (
                {"name": self.context_name, "chars": len(self.context_text)}
                if self.context_text
                else None
            ),
            "search_mode": self.search_mode,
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


def _candidate_conversations(
    *,
    source: str,
    upload_id: str | None,
    text: str | None,
    platform_agent_id: str | None,
    platform_from: date | None,
    platform_to: date | None,
) -> list[Conversation]:
    """Every valid conversation the source holds, before a limit or a relevance selection."""
    if source == "upload":
        entry = _upload(upload_id)
        if entry is None:
            raise IngestError("upload a file before running an evaluation")
        if entry.blocked:
            raise IngestError("import blocked: more than 20% of records are invalid")
        if not entry.conversations:
            raise IngestError("the uploaded file has no valid conversations")
        return list(entry.conversations)
    if source == "platform":
        if not platform_agent_id:
            raise IngestError("choose a platform agent before running an evaluation")
        agent = platform_agent(platform_agent_id)
        reason = _platform_range_error(agent["captured_at"], platform_from, platform_to)
        if reason:
            raise IngestError(reason)
        return platform_conversations(platform_agent_id, MAX_CONVERSATIONS)
    if source == "sample":
        if not SAMPLE.is_file():
            raise IngestError(f"sample dataset not found: {SAMPLE}")
        imported = parse_csv(
            SAMPLE.read_text(encoding="utf-8"),
            source_ref=SAMPLE.name,
        )
    else:
        if not (text or "").strip():
            raise IngestError("paste a conversation before running an evaluation")
        imported = parse_text(
            text or "",
            source_ref="paste",
        )
    if imported.blocked:
        raise IngestError("import blocked: more than 20% of records are invalid")
    if not imported.conversations:
        raise IngestError("no valid conversations in the source")
    return list(imported.conversations)


def _brief_query(purpose: str | None, context: str | None) -> str | None:
    """The text relevance ranking reads: the typed purpose plus any attached context file."""
    parts = [part.strip() for part in (purpose, context) if part and part.strip()]
    return "\n".join(parts) or None


def _request_custom_metrics(
    request: EvaluationRequest | SourcePreviewRequest,
) -> tuple[CustomMetric, ...]:
    """Validate the run-scoped user-defined metrics against the packaged catalogue."""
    entries = [item.model_dump() for item in request.custom_metrics or []]
    return parse_custom_metrics(entries, load_catalogue())


def _load_source(request: EvaluationRequest) -> list[Conversation]:
    """The conversations one run will evaluate: source order, or ranked by relevance to the brief."""
    candidates = _candidate_conversations(
        source=request.source,
        upload_id=request.upload_id,
        text=request.text,
        platform_agent_id=request.platform_agent_id,
        platform_from=request.platform_from,
        platform_to=request.platform_to,
    )
    selected = select_conversations(
        candidates,
        mode=request.search_mode,
        purpose=_brief_query(request.purpose, request.context),
        limit=request.max_conversations,
    )
    return [conversation for conversation, _ in selected]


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
            metric_ids=request.metric_ids,
            weights=request.weights,
            purpose=request.purpose,
            context=request.context,
            context_name=request.context_name,
            custom_metrics=_request_custom_metrics(request),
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
    # Reject a bad preference now, synchronously, instead of queueing a run that can only fail.
    base_catalogue = load_catalogue()
    custom = parse_custom_metrics(
        [item.model_dump() for item in request.custom_metrics or []], base_catalogue
    )
    catalogue = extend_catalogue(base_catalogue, custom)
    profile_with_metrics(request.profile, request.metric_ids, catalogue)
    if request.weights is not None:
        if len(request.weights) > 64:
            raise ConfigurationError("too many metric weights; at most 64 are accepted")
        for metric_id, raw in request.weights.items():
            if len(str(metric_id)) > 16:
                raise ConfigurationError(f"unknown metric id {str(metric_id)[:16]!r}")
            if not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
                raise ConfigurationError(f"weight for {metric_id!r} must be a finite number")
        normalise_weights(request.weights, catalogue)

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

    context_text = (request.context or "").strip() or None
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
        purpose=(request.purpose or "").strip() or None,
        context_name=((request.context_name or "").strip() or None) if context_text else None,
        context_text=context_text,
        search_mode=request.search_mode,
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
        brief_raw = report.get("brief")
        brief: dict[str, Any] = brief_raw if isinstance(brief_raw, dict) else {}
        context_raw = brief.get("context")
        stored_context: dict[str, Any] = context_raw if isinstance(context_raw, dict) else {}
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
                purpose=str(brief.get("purpose") or "").strip() or None,
                context_name=str(stored_context.get("name") or "").strip() or None,
                context_text=str(stored_context.get("text") or "").strip() or None,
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


@app.middleware("http")
async def _console_is_never_stale(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """The console is edited in place, so a browser must revalidate it, not reuse a cached copy."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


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
                "metric_ids": list(profile.metrics),
                "dimensions": sorted({catalogue.require(item).dimension.value for item in profile.metrics}),
            }
        )
    return result


@app.get("/api/metrics")
def metrics() -> list[dict[str, Any]]:
    catalogue = load_catalogue()
    benchmark = benchmark_metric_ids(catalogue)
    baseline_ids = set(load_baseline(catalogue).all_metric_ids)
    return [
        {
            "id": metric.id,
            "name": metric.name,
            "definition": metric.definition,
            "dimension": metric.dimension.value,
            "method": metric.method,
            "tier": metric.tier,
            "critical": metric.critical,
            "kpi_only": metric.kpi_only,
            "requires": list(metric.requires),
            "benchmark": metric.id in benchmark,
            "baseline": metric.id in baseline_ids,
        }
        for metric in sorted(catalogue.metrics.values(), key=lambda item: item.id)
    ]


_METADATA_LABELS: dict[str, str] = {
    "session_timestamps": "Session timestamps",
    "retrieved_context": "Retrieved context",
    "tool_trace": "Tool traces",
    "user_feedback": "User feedback",
    "reference": "Reference answer",
    "latency": "Latency",
    "tokens": "Token counts",
    "multi_turn": "Multi-turn conversation",
    "citations": "Citations",
    "active": "Active probes",
    "repeated_trials": "Repeated trials",
    "expected_tools": "Expected tool sequence",
}

#: Capabilities a conversation file can actually carry. Probe-only flags (`active`, `repeated_trials`)
#: are not source metadata, so they are reported as metric reasons rather than in this checklist.
_METADATA_KEYS: tuple[str, ...] = (
    "session_timestamps",
    "retrieved_context",
    "tool_trace",
    "user_feedback",
    "reference",
    "latency",
    "tokens",
    "multi_turn",
    "citations",
)

_PREVIEW_CONVERSATIONS = 12


def _capabilities_document(capabilities: Capabilities) -> dict[str, bool]:
    return {
        "retrieved_context": capabilities.retrieved_context,
        "tool_trace": capabilities.tool_trace,
        "user_feedback": capabilities.user_feedback,
        "session_timestamps": capabilities.session_timestamps,
        "reference": capabilities.reference,
        "citations": capabilities.citations,
        "multi_turn": capabilities.multi_turn,
        "latency": capabilities.latency,
        "tokens": capabilities.tokens,
        "active": capabilities.active or capabilities.mode is Mode.ACTIVE,
        "repeated_trials": capabilities.repeated_trials,
        "expected_tools": capabilities.expected_tools,
    }


def _preview_conversation(conversation: Conversation, relevance: float | None) -> dict[str, Any]:
    return {
        "conversation_id": conversation.conversation_id,
        "relevance": relevance,
        "turns": len(conversation.turns),
        "agent_id": conversation.agent_id,
        "intent": conversation.intent,
        "started_at": conversation.started_at,
        "preview": [
            {
                "index": turn.index,
                "role": turn.role.value,
                "text": turn.text[:300],
                "timestamp": turn.timestamp,
            }
            for turn in conversation.turns[:8]
        ],
    }


@app.post("/api/source/preview")
def source_preview(request: SourcePreviewRequest) -> dict[str, Any]:
    """What the run will read, before it runs: selection, preview, metadata check, metric routing.

    No model is called. The routing here is the same function the run uses, so the "not assessable"
    a person sees before starting is what the report will say afterwards.
    """
    base_catalogue = load_catalogue()
    try:
        custom = parse_custom_metrics(
            [item.model_dump() for item in request.custom_metrics or []], base_catalogue
        )
        catalogue = extend_catalogue(base_catalogue, custom)
        profile = profile_with_metrics(request.profile, request.metric_ids, catalogue)
        if request.metric_ids is None and custom:
            profile = replace(
                profile, metrics=profile.metrics + tuple(item.id for item in custom)
            )
        candidates = _candidate_conversations(
            source=request.source,
            upload_id=request.upload_id,
            text=request.text,
            platform_agent_id=request.platform_agent_id,
            platform_from=request.platform_from,
            platform_to=request.platform_to,
        )
    except (ConfigurationError, IngestError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    chosen = select_conversations(
        candidates,
        mode=request.search_mode,
        purpose=_brief_query(request.purpose, request.context),
        limit=request.max_conversations,
    )
    selected = [conversation for conversation, _ in chosen]
    baseline = load_baseline(catalogue)
    capabilities = Capabilities.from_conversations(selected, mode=Mode.PASSIVE)
    routing = route(profile=profile, baseline=baseline, catalogue=catalogue, capabilities=capabilities)

    profile_ids = set(profile.metrics)
    baseline_ids = set(baseline.all_metric_ids)
    custom_ids = {item.id for item in custom}
    scope: list[dict[str, Any]] = []
    not_assessable: list[dict[str, Any]] = []
    for decision in routing.decisions:
        metric = catalogue.require(decision.metric_id)
        scope.append(
            {
                "metric_id": metric.id,
                "name": metric.name,
                "definition": metric.definition,
                "dimension": metric.dimension.value,
                "dimension_label": DIMENSION_LABELS[metric.dimension],
                "method": metric.method,
                "tier": metric.tier,
                "critical": metric.critical,
                "kpi_only": metric.kpi_only,
                "requires": list(metric.requires),
                "status": decision.status.value,
                "reason": decision.reason,
                "in_profile": metric.id in profile_ids,
                "baseline": metric.id in baseline_ids,
                "custom": metric.id in custom_ids,
            }
        )
        if decision.status is Status.NOT_ASSESSABLE:
            missing = [key for key in metric.requires if not capabilities.has(key)]
            conditional = baseline.conditional.get(metric.id)
            if conditional is not None and not capabilities.has(conditional):
                missing.append(conditional)
            missing = list(dict.fromkeys(missing))
            not_assessable.append(
                {
                    "metric_id": metric.id,
                    "name": metric.name,
                    "reason": decision.reason,
                    "missing": missing,
                }
            )

    metadata: list[dict[str, Any]] = []
    for key in _METADATA_KEYS:
        required_by = [
            decision.metric_id
            for decision in routing.decisions
            if key in catalogue.require(decision.metric_id).requires
            or baseline.conditional.get(decision.metric_id) == key
        ]
        metadata.append(
            {
                "key": key,
                "label": _METADATA_LABELS[key],
                "present": capabilities.has(key),
                "required_by": required_by,
                "blocking": [
                    decision.metric_id
                    for decision in routing.decisions
                    if decision.status is Status.NOT_ASSESSABLE
                    and (
                        key in catalogue.require(decision.metric_id).requires
                        or baseline.conditional.get(decision.metric_id) == key
                    )
                    and not capabilities.has(key)
                ],
            }
        )

    name = "Pasted text"
    warnings: list[str] = []
    if request.source == "upload":
        entry = _upload(request.upload_id)
        name = entry.name if entry is not None else "Uploaded file"
        warnings = list(entry.warnings) if entry is not None else []
    elif request.source == "platform":
        name = str(platform_agent(request.platform_agent_id)["name"])
    elif request.source == "sample":
        name = SAMPLE.name

    context_echo = (request.context or "").strip()
    return {
        "source": request.source,
        "name": name,
        "available": len(candidates),
        "selected": len(selected),
        "search_mode": request.search_mode,
        "purpose": (request.purpose or "").strip() or None,
        "context": (
            {"name": request.context_name, "chars": len(context_echo)} if context_echo else None
        ),
        "profile": {
            "id": profile.id,
            "name": profile.name,
            "version": profile.version,
            "threshold": profile.threshold,
            "min_coverage": profile.min_coverage,
            "min_sample": profile.min_sample,
        },
        "conversations": [
            _preview_conversation(conversation, relevance)
            for conversation, relevance in chosen[:_PREVIEW_CONVERSATIONS]
        ],
        "capabilities": _capabilities_document(capabilities),
        "metadata": metadata,
        "not_assessable": not_assessable,
        "scope": scope,
        "routing": {
            "applicable": len(routing.applicable_ids),
            "not_assessable": len(routing.not_assessable),
            "kpi_only": len(routing.kpi_only),
            "judge_families": list(routing.judge_families),
        },
        "warnings": warnings,
    }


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


@app.post("/api/context/extract")
def extract_context_file(request: ContextFileRequest) -> dict[str, Any]:
    """Extract the text of a brief attachment (PDF, DOCX, TXT or MD) before a run.

    The text is masked here and bounded to CONTEXT_MAX_CHARS. The console sends the masked text
    back with the preview and the evaluation, so the same knowledge ranks conversations, is read
    by the judges and grounds Ask AgentLens. Nothing is stored on the server by this call.
    """
    suffix = Path(request.name).suffix.lower()
    if suffix == ".doc":
        raise HTTPException(
            status_code=415,
            detail="legacy .doc files cannot be read; save the document as .docx and try again",
        )
    if suffix not in CONTEXT_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"{suffix or 'this file type'} is not accepted as context; "
                "use a PDF, Word (.docx), TXT or MD file"
            ),
        )
    limits = Limits()
    try:
        if suffix in BINARY_CONTEXT_SUFFIXES:
            if not request.data_base64:
                raise HTTPException(
                    status_code=400, detail=f"send {suffix} files as base64 data, not text"
                )
            try:
                data = base64.b64decode(request.data_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise HTTPException(
                    status_code=400, detail="the uploaded file is not valid base64"
                ) from exc
            document = decode_document(data, name=request.name, limits=limits).document
        else:
            document = decode_text(request.text, name=request.name, limits=limits)
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    extracted = document.plain_text()
    if not extracted.strip():
        reason = " ".join(document.warnings) or f"{request.name} contains no extractable text"
        raise HTTPException(status_code=400, detail=reason)

    masked_text, _analysis, counts = mask_text(extracted)
    truncated = len(masked_text) > CONTEXT_MAX_CHARS
    if truncated:
        masked_text = masked_text[:CONTEXT_MAX_CHARS].rstrip()
    warnings = list(document.warnings)
    if truncated:
        warnings.append(
            f"only the first {CONTEXT_MAX_CHARS:,} characters of the extracted text are kept"
        )
    return {
        "name": Path(request.name).name,
        "format": document.format,
        "chars": len(masked_text),
        "words": len(masked_text.split()),
        "text": masked_text,
        "truncated": truncated,
        "pii_masked": sum(counts.values()),
        "warnings": warnings,
        "pages": document.pages,
    }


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


@app.get("/api/evaluations/{run_id}/recommendations")
def evaluation_recommendations(run_id: str) -> dict[str, Any]:
    """Per-metric explanation, verified evidence and the missing-metadata disclaimer for one run."""
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.report is None:
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    return build_recommendations(run.report)


#: Runs included as companion context: the same newest-first list the History page shows.
ASK_HISTORY_LIMIT = 15


def _history_for_ask(limit: int = ASK_HISTORY_LIMIT) -> list[dict[str, Any]]:
    """Finished runs in this store, newest first, each with its weakest scored metrics."""
    history: list[dict[str, Any]] = []
    for candidate in STORE.list():
        report = candidate.report
        if candidate.status != "done" or report is None:
            continue
        summary = candidate.summary()
        scored = [
            item
            for item in (report.get("metrics") or [])
            if isinstance(item, dict)
            and item.get("status") == "scored"
            and isinstance(item.get("score"), (int, float))
        ]
        scored.sort(key=lambda item: (float(item["score"]), str(item.get("metric_id") or "")))
        summary["weakest"] = [
            {
                "metric_id": item.get("metric_id"),
                "name": item.get("name"),
                "score": item.get("score"),
            }
            for item in scored[:3]
        ]
        history.append(summary)
        if len(history) >= limit:
            break
    return history


@app.post("/api/evaluations/{run_id}/ask")
def ask_agent(run_id: str, request: AskRequest) -> dict[str, Any]:
    """Ask AgentLens about this run, the AgentLens guide or the user's run history.

    Same model credentials as the judge, but the answer is plain text: the provider is built with
    JSON mode off because an endpoint rejects `response_format: json_object` when the prompt does
    not mention JSON. The context is assembled here from the stored report, the masked brief,
    recommendations, the History page's own run list and the static AgentLens guide; nothing
    outside it is fetched, and no score is ever written or changed.
    """
    run = STORE.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run.report is None:
        raise HTTPException(status_code=409, detail=f"run is {run.status}")
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="ask a question about this run")
    try:
        provider = provider_from_env(json_mode=False)
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Ask AgentLens needs the live model endpoint: {exc}",
        ) from exc
    recommendations = build_recommendations(run.report)
    context = build_context(
        run.report,
        purpose=run.purpose,
        context=run.context_text,
        recommendations=recommendations,
        history=_history_for_ask(),
        current_run_id=run.id,
    )
    try:
        answer = answer_question(provider, question=question, context=context)
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=f"the model call failed: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"run_id": run.id, "answer": answer}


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

