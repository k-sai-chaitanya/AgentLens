"""The Phase 8 schema: PostgreSQL, one tenant column per table, immutable evaluation runs.

Every table carries `organization_id` and every foreign key stays inside one organization. The
application reads and writes nothing without that column, so multi-tenancy is a property of the
schema rather than of a caller remembering to filter.

`organizations` names its primary key `organization_id` too, so the rule has no exception.

Runs follow ADR 0003: `evaluation_runs.run_key` is unique per organization and holds the content
hash of conversation input plus the profile, rubric and judge versions. A run row is never updated
except for its own status; a correction inserts a new run that names the run it supersedes. The
normalised tables around it (`run_conversations`, `findings`, `citations`, `rejected_findings`)
exist so questions like "which metric fails most often" are a query, not a scan of stored JSON;
`evaluation_runs.report` keeps the exact document the CLI wrote, and the two must agree.

`audit_log` is append-only: there is no update path, and the API never exposes a delete.

The tables are created by the Alembic baseline in `engine/alembic/versions`; `alembic check` in the
test suite fails if this module and that migration disagree.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from agentlens.domain.conversation import Role, SourceKind

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _quoted(values: tuple[str, ...]) -> str:
    """Render an enum's values for a CHECK constraint, e.g. `'user', 'assistant'`."""
    return ", ".join(f"'{value}'" for value in values)


TURN_ROLES = _quoted(tuple(role.value for role in Role))
SOURCE_KINDS = _quoted(tuple(kind.value for kind in SourceKind))


class Organization(Base):
    """The tenant. Its primary key is the `organization_id` every other table carries."""

    __tablename__ = "organizations"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SourceConnection(Base):
    """A configured input: an upload channel or one platform workspace."""

    __tablename__ = "source_connections"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Connection shape (endpoint, workspace id, sync window). Never credentials: those live in the
    #: platform's own secret store and are referenced by name.
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_source_connections_name"),
        CheckConstraint(f"kind in ({SOURCE_KINDS})", name="kind"),
    )


class Conversation(Base):
    """One conversation, addressed by its content hash so an unchanged input is stored once."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("organization_id", "content_hash", name="uq_conversations_content_hash"),
        Index("ix_conversations_external_id", "organization_id", "external_id"),
        CheckConstraint(f"source_kind in ({SOURCE_KINDS})", name="source_kind"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    #: The identifier the source used. Repeats across uploads; `content_hash` decides identity.
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    source_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("source_connections.connection_id", ondelete="SET NULL")
    )
    agent_id: Mapped[str | None] = mapped_column(String(128))
    agent_version: Mapped[str | None] = mapped_column(String(64))
    intent: Mapped[str | None] = mapped_column(String(128))
    platform_run_id: Mapped[str | None] = mapped_column(String(128))
    platform_trace_id: Mapped[str | None] = mapped_column(String(128))
    feedback: Mapped[str | None] = mapped_column(Text)
    reference_answer: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[str | None] = mapped_column(String(40))
    #: Source metadata as it arrived. Kept verbatim; nothing downstream depends on its shape.
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Turn(Base):
    """One message inside a stored conversation, at its original 1-based index."""

    __tablename__ = "turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "index", name="uq_turns_conversation_id_index"),
        CheckConstraint(f"role in ({TURN_ROLES})", name="role"),
        CheckConstraint('"index" >= 1', name="index_positive"),
    )

    turn_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("conversations.conversation_id", ondelete="CASCADE")
    )
    #: `index` is reserved in PostgreSQL when unquoted, hence the quoted CHECK above.
    index: Mapped[int] = mapped_column("index", Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(128))
    retrieved_context: Mapped[str | None] = mapped_column(Text)
    tool_payload: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    tokens: Mapped[int | None] = mapped_column(Integer)


class EvaluationRun(Base):
    """One immutable evaluation record, keyed by content (ADR 0003)."""

    __tablename__ = "evaluation_runs"
    __table_args__ = (
        UniqueConstraint("organization_id", "run_key", name="uq_evaluation_runs_run_key"),
        Index("ix_evaluation_runs_created_at", "organization_id", "created_at"),
        CheckConstraint("status in ('queued', 'running', 'done', 'error')", name="status"),
        CheckConstraint("mode in ('passive', 'interactive')", name="mode"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    run_key: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    judge_name: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: The exact document the CLI writes for the same input. Never rewritten after `done`.
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    #: Set on a correction: this run replaces the named one without deleting or editing it.
    supersedes_run_key: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RunConversation(Base):
    """Sample membership plus the per-conversation score, so a run's roster survives findings."""

    __tablename__ = "run_conversations"

    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("evaluation_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True),
        ForeignKey("conversations.conversation_id", ondelete="CASCADE"),
        primary_key=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    score: Mapped[float | None] = mapped_column(Float)
    not_assessable: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)


class Finding(Base):
    """A scored finding. `scored` is the trust gate: unverified evidence stays in the run but not here."""

    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "conversation_id", "metric_id", name="uq_findings_run_conversation_metric"
        ),
        Index("ix_findings_metric_id", "organization_id", "metric_id"),
    )

    finding_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("evaluation_runs.run_id", ondelete="CASCADE")
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("conversations.conversation_id", ondelete="CASCADE")
    )
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    raw: Mapped[int] = mapped_column(Integer, nullable=False)
    normalised: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RejectedFinding(Base):
    """A judge claim that was excluded from scoring, kept visible for the review queue."""

    __tablename__ = "rejected_findings"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "conversation_id", "metric_id", name="uq_rejected_findings_run_conversation_metric"
        ),
        Index("ix_rejected_findings_metric_id", "organization_id", "metric_id"),
    )

    rejected_finding_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("evaluation_runs.run_id", ondelete="CASCADE")
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("conversations.conversation_id", ondelete="CASCADE")
    )
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    raw: Mapped[int] = mapped_column(Integer, nullable=False)
    normalised: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Citation(Base):
    """The quote a finding cites, with the verification verdict exactly as it was decided."""

    __tablename__ = "citations"
    __table_args__ = (
        CheckConstraint(
            "(finding_id IS NULL) <> (rejected_finding_id IS NULL)", name="one_parent"
        ),
        Index("ix_citations_finding_id", "finding_id"),
        Index("ix_citations_rejected_finding_id", "rejected_finding_id"),
    )

    citation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    finding_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("findings.finding_id", ondelete="CASCADE")
    )
    rejected_finding_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("rejected_findings.rejected_finding_id", ondelete="CASCADE")
    )
    turn: Mapped[int] = mapped_column(Integer, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    view: Mapped[str] = mapped_column(String(16), nullable=False)


class Review(Base):
    """A human decision on one rejected finding. One row per (run, conversation, metric)."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "conversation_id", "metric_id", name="uq_reviews_run_conversation_metric"
        ),
        Index("ix_reviews_status", "organization_id", "status"),
        CheckConstraint("status in ('open', 'labeled', 'skipped')", name="status"),
    )

    review_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("evaluation_runs.run_id", ondelete="CASCADE")
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("conversations.conversation_id", ondelete="CASCADE")
    )
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Why the finding was rejected, copied from the citation verdict that failed.
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    reviewer: Mapped[str | None] = mapped_column(String(255))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Label(Base):
    """The ground truth a review produced, used by calibration and by judge agreement.

    The rating is the same 0-4 scale `domain/labels.py` reads from a labelled-set file, so a label
    captured here and a label exported from a spreadsheet mean the same thing. `provenance` keeps the
    ADR 0005 rule visible in the data: only `human` labels may gate a release.
    """

    __tablename__ = "labels"
    __table_args__ = (
        UniqueConstraint("review_id", name="uq_labels_review_id"),
        Index("ix_labels_created_at", "organization_id", "created_at"),
        CheckConstraint("rating BETWEEN 0 AND 4", name="rating_range"),
        CheckConstraint("provenance in ('human', 'synthetic', 'model')", name="provenance"),
    )

    label_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    review_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("reviews.review_id", ondelete="CASCADE")
    )
    metric_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64))
    provenance: Mapped[str] = mapped_column(String(16), nullable=False, default="human")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Calibration(Base):
    """One calibration measurement, e.g. judge-versus-human agreement for a profile."""

    __tablename__ = "calibrations"
    __table_args__ = (
        Index("ix_calibrations_created_at", "organization_id", "created_at"),
        CheckConstraint("sample_size >= 0", name="sample_size_non_negative"),
    )

    calibration_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    agreement: Mapped[float | None] = mapped_column(Float)
    kappa: Mapped[float | None] = mapped_column(Float)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    threshold: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuditEntry(Base):
    """Append-only record of who changed what. There is deliberately no update or delete path."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_created_at", "organization_id", "created_at"),)

    entry_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organizations.organization_id", ondelete="CASCADE")
    )
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "AuditEntry",
    "Base",
    "Calibration",
    "Citation",
    "Conversation",
    "EvaluationRun",
    "Finding",
    "Label",
    "Organization",
    "RejectedFinding",
    "Review",
    "RunConversation",
    "SourceConnection",
    "Turn",
]
