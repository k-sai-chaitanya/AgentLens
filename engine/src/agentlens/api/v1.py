"""The `/v1` read surface: the ledger, for anything that is not the prototype console.

Every route here is read-only and scoped to the configured organization, so a caller cannot see
another tenant's runs by guessing a key. Without a database the routes answer `503` with the reason
— a missing ledger must not look like an empty one.

`/v1/health` always answers 200 and states the database verdict in the body. It is a report, not a
readiness gate: a gate belongs with authentication, so that a failure cannot be mistaken for an
outage on a machine that simply has no database configured.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from agentlens import __version__
from agentlens.api import persistence
from agentlens.api.persistence import Persister, StoredRun, StoredRunSummary
from agentlens.domain.config import ConfigurationError
from agentlens.ingest.mask import mask
from agentlens.store.session import probe
from agentlens.store.settings import DatabaseSettings

router = APIRouter(prefix="/v1")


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


@router.get("/summary")
def summary() -> dict[str, Any]:
    """What the overview page needs: how much is stored and what the newest run was."""
    persister = _ledger()
    latest = persister.list_runs(1)
    return {
        "organization": {"slug": persister.slug, "id": str(persister.organization_id)},
        "stored_runs": persister.count(),
        "latest": _summary(latest[0]) if latest else None,
    }


@router.get("/evaluations")
def evaluations(limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
    persister = _ledger()
    runs = persister.list_runs(limit)
    return {"count": persister.count(), "runs": [_summary(run) for run in runs]}


@router.get("/evaluations/{run_key}")
def evaluation(run_key: str) -> dict[str, Any]:
    record = _summary_of(run_key)
    return _summary(record)


@router.get("/evaluations/{run_key}/report")
def evaluation_report(run_key: str) -> dict[str, Any]:
    """The exact document the CLI would have written for the same input."""
    return _full(run_key).report


@router.get("/evaluations/{run_key}/conversations")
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


@router.get("/evaluations/{run_key}/conversations/{conversation_id:path}")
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
