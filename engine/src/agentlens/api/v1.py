"""The `/v1` surface for anything that is not the prototype console.

The ledger routes here are read-only and scoped to the configured organization, so a caller cannot
see another tenant's runs by guessing a key. Without a database they answer `503` with the reason
— a missing ledger must not look like an empty one.

Two routes are not ledger reads: `POST /uploads` and `POST /uploads/sample` parse a file into the
process-scoped upload store that the console already uses, so a caller can upload and then evaluate
in two calls. The upload itself is never stored; the run it produces is.

`/v1/health` always answers 200 and states the database verdict in the body. It is a report, not a
readiness gate: a gate belongs with authentication, so that a failure cannot be mistaken for an
outage on a machine that simply has no database configured.
"""

from __future__ import annotations

import base64
import binascii
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from agentlens import __version__
from agentlens.api import persistence, uploads
from agentlens.api.auth import require_bearer
from agentlens.api.persistence import Persister, StoredRun, StoredRunSummary
from agentlens.api.runs import SAMPLE, benchmark_metric_ids, evaluate_conversations
from agentlens.api.runs import profiles as load_profiles
from agentlens.domain.config import ConfigurationError, load_baseline, load_catalogue
from agentlens.domain.conversation import Conversation
from agentlens.ingest import IngestError, parse_csv, parse_text
from agentlens.ingest.mask import mask
from agentlens.judges.base import ModelProvider
from agentlens.judges.provider_openai import provider_from_env
from agentlens.pipeline.diff import diff_reports
from agentlens.store import LedgerError
from agentlens.store.session import probe
from agentlens.store.settings import DatabaseSettings

#: `/v1/health` answers without a token; everything a caller could act on hangs off `guarded`, so a
#: new route is protected by default rather than by remembering to add a dependency.
router = APIRouter(prefix="/v1")
guarded = APIRouter(dependencies=[Depends(require_bearer)])
router.include_router(guarded)

LOGGER = logging.getLogger("agentlens.api.v1")
MAX_JOBS = 200


class EvaluationRequest(BaseModel):
    """A run over pasted text, the packaged sample, or an upload already parsed by `/v1/uploads`."""

    profile: str = "support"
    judge: Literal["fake", "llm", "nlp"] = "fake"
    source: Literal["paste", "sample", "upload"] = "paste"
    text: str | None = Field(default=None, max_length=10_000_000)
    upload_id: str | None = Field(default=None, max_length=80)
    max_conversations: int = Field(default=4, ge=1, le=500)


class UploadRequest(BaseModel):
    """A file posted as JSON. Binary sources arrive base64 because the body is not multipart."""

    name: str = Field(min_length=1, max_length=255)
    text: str = Field(default="", max_length=10_000_000)
    data_base64: str | None = Field(default=None, max_length=20_000_000)
    profile: str | None = Field(default=None, max_length=200)
    auto: bool = True


@dataclass
class Job:
    """A run in progress. Process-scoped by design; the result it produces is not."""

    id: str
    status: str
    created_at: str
    profile: str
    judge: str
    source: str
    sample_size: int = 0
    run_key: str | None = None
    overall: float | None = None
    coverage_pct: float | None = None
    verdict: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "profile": self.profile,
            "judge": self.judge,
            "source": self.source,
            "sample_size": self.sample_size,
            "run_key": self.run_key,
            "overall": self.overall,
            "coverage_pct": self.coverage_pct,
            "verdict": self.verdict,
            "error": self.error,
            "poll": f"/v1/jobs/{self.id}",
        }


JOBS: dict[str, Job] = {}
IDEMPOTENCY: dict[str, str] = {}
JOB_LOCK = threading.Lock()


@router.get("/health")
def health() -> dict[str, Any]:
    try:
        settings = DatabaseSettings.from_env()
    except ConfigurationError as exc:
        database: dict[str, Any] = {
            "configured": False,
            "reachable": False,
            "target": None,
            "server_version": None,
            "error": str(exc),
        }
    else:
        database = probe(settings)
    return {
        "status": "ok" if database["reachable"] else "degraded",
        "version": __version__,
        "database": database,
    }


@guarded.get("/profiles")
def profiles() -> list[dict[str, Any]]:
    """The profiles a run may name, with the dimensions they cover."""
    catalogue = load_catalogue()
    result: list[dict[str, Any]] = []
    for profile in load_profiles().values():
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
                "dimensions": sorted(
                    {catalogue.require(item).dimension.value for item in profile.metrics}
                ),
            }
        )
    return result


@guarded.get("/metrics")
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


@guarded.post("/uploads", status_code=201)
def create_upload(request: UploadRequest) -> dict[str, Any]:
    """Parse a file and keep it for the life of the process so a queued run can name it.

    Nothing is written to the ledger here; `POST /v1/evaluations` with `source: "upload"` records
    the run. A suffix outside the accepted set is refused with `422`, like every other bad input on
    this surface.
    """
    data = None
    if request.data_base64:
        try:
            data = base64.b64decode(request.data_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail="the uploaded file is not valid base64"
            ) from exc
    try:
        entry = uploads.store(request.name, request.text, data, request.profile, request.auto)
    except (IngestError, ConfigurationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return entry.summary()


@guarded.post("/uploads/sample", status_code=201)
def create_sample_upload() -> dict[str, Any]:
    """Load the golden sample through the same path a caller's own file takes."""
    if not SAMPLE.is_file():
        raise HTTPException(status_code=500, detail=f"sample dataset not found: {SAMPLE}")
    try:
        entry = uploads.store(SAMPLE.name, SAMPLE.read_text(encoding="utf-8"))
    except IngestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return entry.summary()


@guarded.post("/evaluations", status_code=202)
def create_evaluation(
    request: EvaluationRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    """Queue a run and return the job. The result is written to the ledger when it finishes."""
    _ledger()
    if idempotency_key:
        with JOB_LOCK:
            known = IDEMPOTENCY.get(idempotency_key)
            job = JOBS.get(known) if known else None
        if job is not None:
            return {**job.as_dict(), "idempotent": True}

    if request.profile not in load_profiles():
        raise HTTPException(status_code=422, detail=f"unknown profile {request.profile!r}")
    conversations = _conversations(request)
    try:
        provider = provider_from_env() if request.judge == "llm" else None
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    job = Job(
        id="job-" + uuid.uuid4().hex[:12],
        status="queued",
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        profile=request.profile,
        judge=request.judge,
        source=request.source,
        sample_size=len(conversations),
    )
    with JOB_LOCK:
        JOBS[job.id] = job
        if idempotency_key:
            IDEMPOTENCY[idempotency_key] = job.id
        _trim_jobs()
    threading.Thread(
        target=_execute_job,
        args=(job, conversations, request, provider),
        name=job.id,
        daemon=True,
    ).start()
    return job.as_dict()


@guarded.get("/jobs/{job_id}")
def job(job_id: str) -> dict[str, Any]:
    with JOB_LOCK:
        found = JOBS.get(job_id)
        if found is None:
            raise HTTPException(status_code=404, detail="job not found")
        return found.as_dict()


def _conversations(request: EvaluationRequest) -> list[Conversation]:
    """Resolve the request's source into conversations, refusing a source that cannot produce one."""
    if request.source == "upload":
        entry = uploads.get(request.upload_id)
        if entry is None:
            raise HTTPException(
                status_code=422, detail="unknown upload_id; upload the file at /v1/uploads first"
            )
        source_conversations = entry.conversations
        blocked = entry.blocked
    else:
        try:
            if request.source == "sample":
                if not SAMPLE.is_file():
                    raise HTTPException(
                        status_code=500, detail=f"sample dataset not found: {SAMPLE}"
                    )
                imported = parse_csv(SAMPLE.read_text(encoding="utf-8"), source_ref=SAMPLE.name)
            else:
                if not (request.text or "").strip():
                    raise HTTPException(
                        status_code=422, detail="paste a conversation before evaluating"
                    )
                imported = parse_text(request.text or "", source_ref="paste")
        except IngestError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        source_conversations = imported.conversations
        blocked = imported.blocked

    if blocked:
        raise HTTPException(
            status_code=422, detail="import blocked: more than 20% of records are invalid"
        )
    conversations = list(source_conversations[: request.max_conversations])
    if not conversations:
        raise HTTPException(status_code=422, detail="no valid conversations in the source")
    return conversations


def _execute_job(
    job: Job,
    conversations: list[Conversation],
    request: EvaluationRequest,
    provider: ModelProvider | None,
) -> None:
    job.status = "running"
    try:
        report = evaluate_conversations(
            conversations,
            profile_id=request.profile,
            judge_name=request.judge,
            provider=provider,
        )
        payload = report.to_dict()
        persister = persistence.current()
        if persister is None:
            raise RuntimeError("ledger is not configured")
        persister.record(payload, conversations, actor="v1")
    except Exception as exc:  # a job must end in a status a client can read, never hang queued
        LOGGER.exception("v1 job %s failed", job.id)
        job.status = "error"
        job.error = f"{type(exc).__name__}: {exc}"
        return

    score = _dict(payload.get("score"))
    verdict = _dict(payload.get("verdict"))
    job.run_key = str(payload.get("run_key"))
    job.overall = score.get("overall")
    job.coverage_pct = score.get("coverage_pct")
    job.verdict = verdict.get("verdict")
    job.status = "done"


def _trim_jobs() -> None:
    """Keep the registry bounded: oldest finished jobs go first. Call with JOB_LOCK held."""
    if len(JOBS) <= MAX_JOBS:
        return
    for job_id in sorted(JOBS, key=lambda key: JOBS[key].created_at):
        if JOBS[job_id].status in {"done", "error"}:
            JOBS.pop(job_id, None)
            for key, mapped in list(IDEMPOTENCY.items()):
                if mapped == job_id:
                    IDEMPOTENCY.pop(key, None)
        if len(JOBS) <= MAX_JOBS:
            return


@guarded.get("/evaluations/{before_key}/diff/{after_key}")
def evaluation_diff(before_key: str, after_key: str) -> dict[str, Any]:
    """What changed between two stored runs. Refused when a score would not mean the same thing."""
    persister = _ledger()
    before = persister.report(before_key)
    after = persister.report(after_key)
    if before is None or after is None:
        raise HTTPException(status_code=404, detail="run not found")
    payload = diff_reports(before, after)
    if not payload["comparable"]:
        raise HTTPException(
            status_code=409,
            detail={"message": "runs are not comparable", "reasons": payload["reasons"]},
        )
    return payload


@guarded.get("/summary")
def summary() -> dict[str, Any]:
    """What the overview page needs: how much is stored and what the newest run was."""
    persister = _ledger()
    latest = persister.list_runs(1)
    return {
        "organization": {"slug": persister.slug, "id": str(persister.organization_id)},
        "stored_runs": persister.count(),
        "latest": _summary(latest[0]) if latest else None,
    }


@guarded.get("/evaluations")
def evaluations(limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
    persister = _ledger()
    runs = persister.list_runs(limit)
    return {"count": persister.count(), "runs": [_summary(run) for run in runs]}


@guarded.get("/evaluations/{run_key}")
def evaluation(run_key: str) -> dict[str, Any]:
    record = _summary_of(run_key)
    return _summary(record)


@guarded.get("/evaluations/{run_key}/report")
def evaluation_report(run_key: str) -> dict[str, Any]:
    """The exact document the CLI would have written for the same input."""
    return _full(run_key).report


@guarded.get("/evaluations/{run_key}/conversations")
def conversations(run_key: str) -> dict[str, Any]:
    record = _full(run_key)
    entries = _entries(record.report)
    roster = [
        {
            "conversation_id": conversation.conversation_id,
            "score": entries.get(conversation.conversation_id, {}).get("score"),
            "turns": len(conversation.turns),
            "findings": len(entries.get(conversation.conversation_id, {}).get("findings", [])),
            "rejected": len(entries.get(conversation.conversation_id, {}).get("rejected", [])),
        }
        for conversation in record.conversations
    ]
    return {"run_key": run_key, "conversations": roster}


@guarded.get("/evaluations/{run_key}/conversations/{conversation_id:path}")
def conversation(run_key: str, conversation_id: str) -> dict[str, Any]:
    """One transcript, masked for display, with the findings and the rejected claims about it."""
    record = _full(run_key)
    entry = _entries(record.report).get(conversation_id)
    source = next(
        (item for item in record.conversations if item.conversation_id == conversation_id),
        None,
    )
    if entry is None or source is None:
        raise HTTPException(status_code=404, detail="conversation not found in this run")

    masked = mask(source)
    return {
        "run_key": run_key,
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


class ReviewLabel(BaseModel):
    """The human ground truth for one rejected finding, on the 0-4 scale calibration uses."""

    rating: int = Field(ge=0, le=4)
    reason_code: str | None = Field(default=None, max_length=64)
    reviewer: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=2000)


@guarded.get("/reviews")
def reviews(
    include_decided: bool = False,
    limit: int = Query(default=50, ge=1, le=500),
) -> list[dict[str, Any]]:
    """The review queue: rejected findings that no score used."""
    persister = _ledger()
    return [
        {
            "review_id": str(item.review_id),
            "status": item.status,
            "run_key": item.run_key,
            "conversation_id": item.conversation_id,
            "metric_id": item.metric_id,
            "reason": item.reason,
            "raw": item.raw,
            "confidence": item.confidence,
            "rationale": item.rationale,
            "evidence_verified": item.evidence_verified,
            "rating": item.rating,
            "reviewer": item.reviewer,
            "note": item.note,
            "created_at": item.created_at.isoformat(timespec="seconds"),
            "decided_at": item.decided_at.isoformat(timespec="seconds") if item.decided_at else None,
        }
        for item in persister.reviews(include_decided=include_decided, limit=limit)
    ]


@guarded.post("/reviews/{review_id}/label")
def label_review_route(review_id: str, body: ReviewLabel) -> dict[str, Any]:
    """Record ground truth. A review that already carries a decision is refused with 409."""
    persister = _ledger()
    decision = _decide(
        persister,
        review_id,
        lambda parsed: persister.label(
            parsed,
            rating=body.rating,
            reason_code=body.reason_code,
            reviewer=body.reviewer,
            note=body.note,
        ),
    )
    return {
        "review_id": str(decision.review_id),
        "status": decision.status,
        "rating": decision.rating,
        "reason_code": decision.reason_code,
        "provenance": decision.provenance,
        "decided_at": decision.decided_at.isoformat(timespec="seconds")
        if decision.decided_at
        else None,
    }


@guarded.post("/reviews/{review_id}/skip")
def skip_review_route(review_id: str) -> dict[str, Any]:
    """Decide not to label this finding. Recorded as a decision, not as a deletion."""
    persister = _ledger()
    decision = _decide(persister, review_id, lambda parsed: persister.skip(parsed, reviewer="v1"))
    return {
        "review_id": str(decision.review_id),
        "status": decision.status,
        "decided_at": decision.decided_at.isoformat(timespec="seconds")
        if decision.decided_at
        else None,
    }


def _decide(persister: Persister, review_id: str, action: Any) -> Any:
    try:
        parsed = uuid.UUID(review_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="review not found") from exc
    try:
        return action(parsed)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="review not found") from exc
    except LedgerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _ledger() -> Persister:
    persister = persistence.current()
    if persister is None:
        raise HTTPException(
            status_code=503,
            detail=persistence.current_error()
            or "ledger is not configured; set AGENTLENS_DATABASE_URL",
        )
    return persister


def _summary_of(run_key: str) -> StoredRunSummary:
    record = _ledger().find_summary(run_key)
    if record is None:
        raise HTTPException(status_code=404, detail="run not found")
    return record


def _full(run_key: str) -> StoredRun:
    record = _ledger().get(run_key)
    if record is None:
        raise HTTPException(status_code=404, detail="run not found")
    return record


def _entries(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("conversation_id")): item
        for item in report.get("conversations", [])
        if isinstance(item, dict)
    }


def _summary(record: StoredRunSummary) -> dict[str, Any]:
    report = record.report
    profile = _dict(report.get("profile"))
    judge = _dict(report.get("judge"))
    score = _dict(report.get("score"))
    verdict = _dict(report.get("verdict"))
    return {
        "run_key": record.run_key,
        "created_at": record.created_at,
        "supersedes_run_key": record.supersedes_run_key,
        "profile": {"id": profile.get("id"), "version": profile.get("version")},
        "judge": {"name": judge.get("name"), "families": judge.get("families")},
        "mode": report.get("mode"),
        "sample_size": report.get("sample_size"),
        "overall": score.get("overall"),
        "coverage_pct": score.get("coverage_pct"),
        "verdict": verdict.get("verdict"),
        "critical_failures": report.get("critical_failures"),
        "evidence": report.get("evidence"),
        "judge_usage": report.get("judge_usage"),
    }


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


__all__ = ["router"]
