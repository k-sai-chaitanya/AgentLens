"""Writing an evaluation report into the ledger, and reading it back.

ADR 0003 decides the rules here: a run is identified by `run_key`, a stored run is never edited, and
identical input *and* an identical judgement return the stored row instead of a second one. The key
carries a digest of the findings, so two model runs that disagree are two records — a model judge is
not deterministic, and dropping the second judgement would lose evidence silently. A correction is a
new run that names the run it supersedes; the old row keeps its report so a diff is possible months
later.

The stored document is the exact `EvaluationReport.to_dict()` the CLI writes, and the normalised
tables around it are a projection of the same document: `run_conversations` keeps the roster and the
per-conversation score, `findings` and `citations` make queries possible, `rejected_findings` keeps
what the judge claimed but could not support. `record_report` writes both from one input, so they
cannot disagree.

Recording is idempotent per organization and run key. It never updates a row.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from agentlens.domain.conversation import Conversation as DomainConversation
from agentlens.store.models import (
    AuditEntry,
    Citation,
    Conversation,
    EvaluationRun,
    Finding,
    Label,
    Organization,
    RejectedFinding,
    Review,
    RunConversation,
    Turn,
)


class LedgerError(ValueError):
    """A document cannot be recorded: missing tenant, unknown run to supersede, malformed report."""


@dataclass(frozen=True, slots=True)
class ReviewItem:
    """One queued review, with the claim it came from and any decision already taken."""

    review_id: uuid.UUID
    status: str
    run_key: str
    conversation_id: str
    metric_id: str
    reason: str
    raw: int | None
    confidence: float | None
    rationale: str | None
    evidence_verified: bool | None
    created_at: datetime
    decided_at: datetime | None
    reviewer: str | None
    note: str | None
    rating: int | None


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    """What a label or a skip did. A decision is never edited; a second one is refused."""

    review_id: uuid.UUID
    status: str
    rating: int | None
    reason_code: str | None
    provenance: str | None
    decided_at: datetime | None


@dataclass(frozen=True, slots=True)
class RecordedRun:
    """The outcome of a record call. `created` is False when the key was already stored."""

    run_id: uuid.UUID
    run_key: str
    created: bool
    supersedes_run_key: str | None = None


def find_run(
    session: Session,
    organization_id: uuid.UUID,
    run_key: str,
) -> EvaluationRun | None:
    return session.scalars(
        select(EvaluationRun).where(
            EvaluationRun.organization_id == organization_id,
            EvaluationRun.run_key == run_key,
        )
    ).first()


def load_report(
    session: Session,
    organization_id: uuid.UUID,
    run_key: str,
) -> dict[str, Any] | None:
    """The stored document, byte-for-byte as it was recorded, or None."""
    run = find_run(session, organization_id, run_key)
    if run is None or run.report is None:
        return None
    return dict(run.report)


def record_report(
    session: Session,
    *,
    organization_id: uuid.UUID,
    report: Mapping[str, Any],
    conversations: Sequence[DomainConversation] = (),
    supersedes_run_key: str | None = None,
    actor: str = "system",
) -> RecordedRun:
    """Store one finished report and its normalised projection.

    Args:
        session: an open session; the caller owns the transaction.
        organization_id: the tenant the run belongs to.
        report: `EvaluationReport.to_dict()`.
        conversations: the exact conversations that were evaluated. When given, their turns are
            stored too; when omitted the report alone is recorded (conversation rows are still
            created from the document, without turns).
        supersedes_run_key: names the run this one corrects. Must already exist for the tenant.
        actor: who recorded it, for the audit entry.

    Raises:
        LedgerError: for a malformed document or a supersede target that does not exist.
        LookupError: when the organization does not exist.
    """
    run_key = str(report.get("run_key") or "").strip()
    if not run_key:
        raise LedgerError("report has no run_key")
    if session.get(Organization, organization_id) is None:
        raise LookupError(f"unknown organization {organization_id}")

    existing = find_run(session, organization_id, run_key)
    if existing is not None:
        return RecordedRun(
            run_id=existing.run_id,
            run_key=existing.run_key,
            created=False,
            supersedes_run_key=existing.supersedes_run_key,
        )

    if (
        supersedes_run_key is not None
        and find_run(session, organization_id, supersedes_run_key) is None
    ):
        raise LedgerError(
            f"cannot supersede run {supersedes_run_key!r}: not found for this organization"
        )

    profile = _mapping(report.get("profile"), "profile")
    judge = _mapping(report.get("judge"), "judge")
    entries = _sequence(report.get("conversations"), "conversations")

    run_kwargs: dict[str, Any] = {
        "organization_id": organization_id,
        "run_key": run_key,
        "profile_id": str(profile.get("id") or ""),
        "profile_version": int(profile.get("version") or 0),
        "judge_name": str(judge.get("name") or ""),
        "mode": str(report.get("mode") or ""),
        "status": "done",
        "sample_size": int(report.get("sample_size") or len(entries)),
        "report": dict(report),
        "supersedes_run_key": supersedes_run_key,
    }
    created_at = _created_at(report.get("created_at"))
    if created_at is not None:
        run_kwargs["created_at"] = created_at
    if not run_kwargs["profile_id"]:
        raise LedgerError("report has no profile id")
    if not run_kwargs["judge_name"]:
        raise LedgerError("report has no judge name")

    run = EvaluationRun(**run_kwargs)
    session.add(run)
    session.flush()

    by_external_id = {item.conversation_id: item for item in conversations}
    for entry in entries:
        conversation = _store_conversation(
            session,
            organization_id=organization_id,
            entry=_mapping(entry, "conversation entry"),
            domain=by_external_id.get(str(entry.get("conversation_id"))),
        )
        session.add(
            RunConversation(
                organization_id=organization_id,
                run_id=run.run_id,
                conversation_id=conversation.conversation_id,
                score=_optional_float(entry.get("score")),
                not_assessable=list(_sequence(entry.get("not_assessable"), "not_assessable")),
            )
        )
        for finding in _sequence(entry.get("findings"), "findings"):
            _store_finding(
                session,
                organization_id=organization_id,
                run_id=run.run_id,
                conversation_id=conversation.conversation_id,
                finding=_mapping(finding, "finding"),
                rejected=False,
            )
        for finding in _sequence(entry.get("rejected"), "rejected"):
            record = _mapping(finding, "rejected finding")
            _store_finding(
                session,
                organization_id=organization_id,
                run_id=run.run_id,
                conversation_id=conversation.conversation_id,
                finding=record,
                rejected=True,
            )
            session.add(
                Review(
                    organization_id=organization_id,
                    run_id=run.run_id,
                    conversation_id=conversation.conversation_id,
                    metric_id=str(record.get("metric_id") or ""),
                    reason=_rejection_reason(record),
                    status="open",
                )
            )

    session.add(
        AuditEntry(
            organization_id=organization_id,
            actor=actor,
            action="run.recorded",
            entity_type="evaluation_run",
            entity_id=str(run.run_id),
            payload={
                "run_key": run_key,
                "supersedes_run_key": supersedes_run_key,
                "sample_size": run.sample_size,
            },
        )
    )
    return RecordedRun(run.run_id, run_key, created=True, supersedes_run_key=supersedes_run_key)


def list_reviews(
    session: Session,
    organization_id: uuid.UUID,
    *,
    include_decided: bool = False,
    limit: int = 200,
) -> list[ReviewItem]:
    """The review queue, newest first: one row per rejected finding, with the claim attached."""
    statement = (
        select(
            Review,
            EvaluationRun.run_key,
            Conversation.external_id,
            RejectedFinding,
            Label.rating,
        )
        .join(EvaluationRun, EvaluationRun.run_id == Review.run_id)
        .join(Conversation, Conversation.conversation_id == Review.conversation_id)
        .outerjoin(
            RejectedFinding,
            and_(
                RejectedFinding.run_id == Review.run_id,
                RejectedFinding.conversation_id == Review.conversation_id,
                RejectedFinding.metric_id == Review.metric_id,
            ),
        )
        .outerjoin(Label, Label.review_id == Review.review_id)
        .where(Review.organization_id == organization_id)
        .order_by(Review.created_at.desc())
        .limit(limit)
    )
    if not include_decided:
        statement = statement.where(Review.status == "open")

    items: list[ReviewItem] = []
    for review, run_key, external_id, rejected, rating in session.execute(statement):
        items.append(
            ReviewItem(
                review_id=review.review_id,
                status=review.status,
                run_key=run_key,
                conversation_id=external_id,
                metric_id=review.metric_id,
                reason=review.reason,
                raw=None if rejected is None else rejected.raw,
                confidence=None if rejected is None else rejected.confidence,
                rationale=None if rejected is None else rejected.rationale,
                evidence_verified=None if rejected is None else rejected.evidence_verified,
                created_at=review.created_at,
                decided_at=review.decided_at,
                reviewer=review.reviewer,
                note=review.note,
                rating=rating,
            )
        )
    return items


def label_review(
    session: Session,
    *,
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    rating: int,
    reason_code: str | None = None,
    reviewer: str | None = None,
    note: str | None = None,
    provenance: str = "human",
) -> ReviewDecision:
    """Record the human ground truth for one review. A review with a decision already is refused."""
    if not 0 <= rating <= 4:
        raise LedgerError(f"rating must be 0-4, got {rating}")
    if provenance not in ("human", "synthetic", "model"):
        raise LedgerError(f"provenance must be human, synthetic or model, got {provenance!r}")

    review = _review(session, organization_id, review_id)
    if review.status != "open":
        raise LedgerError(f"review {review_id} is already {review.status}")

    decided_at = datetime.now(UTC)
    review.status = "labeled"
    review.decided_at = decided_at
    review.reviewer = reviewer
    review.note = note
    session.add(
        Label(
            organization_id=organization_id,
            review_id=review.review_id,
            metric_id=review.metric_id,
            rating=rating,
            reason_code=reason_code,
            provenance=provenance,
        )
    )
    session.add(
        AuditEntry(
            organization_id=organization_id,
            actor=reviewer or "reviewer",
            action="review.labeled",
            entity_type="review",
            entity_id=str(review_id),
            payload={"rating": rating, "reason_code": reason_code, "provenance": provenance},
        )
    )
    session.flush()
    return ReviewDecision(
        review.review_id, review.status, rating, reason_code, provenance, decided_at
    )


def skip_review(
    session: Session,
    *,
    organization_id: uuid.UUID,
    review_id: uuid.UUID,
    reviewer: str | None = None,
    note: str | None = None,
) -> ReviewDecision:
    """Decide not to label this finding. A skip is a decision, so it is recorded like one."""
    review = _review(session, organization_id, review_id)
    if review.status != "open":
        raise LedgerError(f"review {review_id} is already {review.status}")

    decided_at = datetime.now(UTC)
    review.status = "skipped"
    review.decided_at = decided_at
    review.reviewer = reviewer
    review.note = note
    session.add(
        AuditEntry(
            organization_id=organization_id,
            actor=reviewer or "reviewer",
            action="review.skipped",
            entity_type="review",
            entity_id=str(review_id),
            payload={"note": note},
        )
    )
    session.flush()
    return ReviewDecision(review.review_id, review.status, None, None, None, decided_at)


def _review(session: Session, organization_id: uuid.UUID, review_id: uuid.UUID) -> Review:
    review = session.get(Review, review_id)
    if review is None or review.organization_id != organization_id:
        raise LookupError(f"review {review_id} not found")
    return review


def _rejection_reason(finding: Mapping[str, Any]) -> str:
    for citation in _sequence(finding.get("citations"), "citations"):
        record = _mapping(citation, "citation")
        if not bool(record.get("verified")):
            return str(record.get("reason") or "citation did not verify")[:255]
    if bool(finding.get("evidence_verified")):
        return "superseded by a deterministic finding"
    return "no verified citation"

def _store_conversation(
    session: Session,
    *,
    organization_id: uuid.UUID,
    entry: Mapping[str, Any],
    domain: DomainConversation | None,
) -> Conversation:
    external_id = str(entry.get("conversation_id") or "").strip()
    content_hash = str(entry.get("content_hash") or "").strip()
    if not external_id or not content_hash:
        raise LedgerError("a conversation entry needs conversation_id and content_hash")

    existing = session.scalars(
        select(Conversation).where(
            Conversation.organization_id == organization_id,
            Conversation.content_hash == content_hash,
        )
    ).first()
    if existing is not None:
        return existing

    conversation = Conversation(
        organization_id=organization_id,
        external_id=external_id,
        content_hash=content_hash,
        source_kind=domain.source.value if domain is not None else "upload",
        source_ref=domain.source_ref if domain is not None else "report",
        agent_id=domain.agent_id if domain is not None else None,
        agent_version=domain.agent_version if domain is not None else None,
        intent=domain.intent if domain is not None else None,
        platform_run_id=domain.platform_run_id if domain is not None else None,
        platform_trace_id=domain.platform_trace_id if domain is not None else None,
        feedback=domain.feedback if domain is not None else None,
        reference_answer=domain.reference_answer if domain is not None else None,
        started_at=domain.started_at if domain is not None else None,
        meta=dict(domain.metadata) if domain is not None else {},
    )
    session.add(conversation)
    session.flush()

    if domain is not None:
        for turn in domain.turns:
            session.add(
                Turn(
                    organization_id=organization_id,
                    conversation_id=conversation.conversation_id,
                    index=turn.index,
                    role=turn.role.value,
                    text=turn.text,
                    tool_name=turn.tool_name,
                    retrieved_context=turn.retrieved_context,
                    tool_payload=turn.tool_payload,
                    latency_ms=turn.latency_ms,
                    tokens=turn.tokens,
                )
            )
    return conversation


def _store_finding(
    session: Session,
    *,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    conversation_id: uuid.UUID,
    finding: Mapping[str, Any],
    rejected: bool,
) -> None:
    common: dict[str, Any] = {
        "organization_id": organization_id,
        "run_id": run_id,
        "conversation_id": conversation_id,
        "metric_id": str(finding.get("metric_id") or ""),
        "raw": int(finding.get("raw") or 0),
        "normalised": float(finding.get("normalised") or 0.0),
        "confidence": float(finding.get("confidence") or 0.0),
        "rationale": str(finding.get("rationale") or ""),
        "source": str(finding.get("source") or ""),
        "critical": bool(finding.get("critical")),
        "confirmed_critical": bool(finding.get("confirmed_critical")),
        "evidence_verified": bool(finding.get("evidence_verified")),
        "scored": bool(finding.get("scored")),
    }
    if not common["metric_id"]:
        raise LedgerError("a finding needs a metric_id")

    finding_id: uuid.UUID | None = None
    rejected_finding_id: uuid.UUID | None = None
    if rejected:
        rejected_row = RejectedFinding(**common)
        session.add(rejected_row)
        session.flush()
        rejected_finding_id = rejected_row.rejected_finding_id
    else:
        finding_row = Finding(**common)
        session.add(finding_row)
        session.flush()
        finding_id = finding_row.finding_id

    for citation in _sequence(finding.get("citations"), "citations"):
        record = _mapping(citation, "citation")
        session.add(
            Citation(
                organization_id=organization_id,
                finding_id=finding_id,
                rejected_finding_id=rejected_finding_id,
                turn=int(record.get("turn") or 0),
                quote=str(record.get("quote") or ""),
                verified=bool(record.get("verified")),
                reason=str(record.get("reason") or "")[:255],
                view=str(record.get("view") or "analysis"),
            )
        )


def _mapping(value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise LedgerError(f"report field {name!r} is not an object")
    return value


def _sequence(value: object, name: str) -> Sequence[Any]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise LedgerError(f"report field {name!r} is not a list")
    return value


def _created_at(value: object) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise LedgerError(f"report created_at is not an ISO timestamp: {value!r}") from exc


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value))


__all__ = [
    "LedgerError",
    "RecordedRun",
    "ReviewDecision",
    "ReviewItem",
    "find_run",
    "label_review",
    "list_reviews",
    "load_report",
    "record_report",
    "skip_review",
]
