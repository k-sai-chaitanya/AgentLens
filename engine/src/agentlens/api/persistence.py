"""The optional link between the prototype API and the PostgreSQL ledger.

The API stays runnable without a database: `Persister.from_env` returns None when
`AGENTLENS_DATABASE_URL` is unset, and in that case runs live and die in memory as before. When a
database is configured, a finished run is written to the ledger and recent runs are reloaded at
start-up, so the console shows history across restarts and the evidence is queryable in SQL.

Recording never fails the evaluation: a database error is reported on the run itself
(`persist_error`) instead of turning a finished report into a failed run.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from agentlens.domain.conversation import Conversation as DomainConversation
from agentlens.domain.conversation import Role, SourceKind, Turn
from agentlens.store import (
    Conversation as StoredConversation,
)
from agentlens.store import (
    DatabaseSettings,
    EvaluationRun,
    Organization,
    RecordedRun,
    ReviewDecision,
    ReviewItem,
    RunConversation,
    engine_for,
    find_run,
    label_review,
    list_reviews,
    probe,
    record_report,
    session_factory,
    session_scope,
    skip_review,
)
from agentlens.store.models import Turn as StoredTurn

ENV_ORGANIZATION_SLUG = "AGENTLENS_ORGANIZATION_SLUG"
ENV_HYDRATE_LIMIT = "AGENTLENS_HYDRATE_LIMIT"
DEFAULT_ORGANIZATION_SLUG = "local"
DEFAULT_HYDRATE_LIMIT = 20


@dataclass(frozen=True, slots=True)
class StoredRun:
    """One run read back from the ledger, with the conversations the console needs to render."""

    run_key: str
    created_at: str | None
    report: dict[str, Any]
    conversations: tuple[DomainConversation, ...]


@dataclass(frozen=True, slots=True)
class StoredRunSummary:
    """A run without its conversations: what a list view needs and nothing more."""

    run_key: str
    created_at: str | None
    report: dict[str, Any]
    supersedes_run_key: str | None


_singleton: Persister | None = None
_singleton_error: str | None = None


def configure(env: Mapping[str, str] | None = None) -> Persister | None:
    """Try to open the ledger once. A failure is recorded, not raised: the API must still boot."""
    global _singleton, _singleton_error
    try:
        persister = Persister.from_env(env)
    except Exception as exc:  # missing DSN, unreachable server, unreadable schema
        install(None)
        _singleton_error = f"{type(exc).__name__}: {exc}"
        return None
    install(persister)
    return persister


def install(persister: Persister | None) -> None:
    """Replace the process-wide handle. Used by `configure` and by tests."""
    global _singleton, _singleton_error
    _singleton = persister
    if persister is not None:
        _singleton_error = None


def current() -> Persister | None:
    return _singleton


def current_error() -> str | None:
    return _singleton_error


class Persister:
    """A process-wide handle on the ledger for one organization."""

    def __init__(
        self,
        *,
        settings: DatabaseSettings,
        organization_id: uuid.UUID,
        slug: str,
        engine: Engine,
        sessions: sessionmaker[Session],
    ) -> None:
        self.settings = settings
        self.organization_id = organization_id
        self.slug = slug
        self.engine = engine
        self.sessions = sessions

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Persister:
        values = dict(os.environ if env is None else env)
        settings = DatabaseSettings.from_env(values)
        slug = (values.get(ENV_ORGANIZATION_SLUG) or DEFAULT_ORGANIZATION_SLUG).strip().lower()
        if not slug:
            slug = DEFAULT_ORGANIZATION_SLUG

        engine = engine_for(settings)
        sessions = session_factory(engine)
        try:
            organization_id = _ensure_organization(sessions, slug)
        except BaseException:
            engine.dispose()
            raise
        return cls(
            settings=settings,
            organization_id=organization_id,
            slug=slug,
            engine=engine,
            sessions=sessions,
        )

    def record(
        self,
        report: Mapping[str, Any],
        conversations: Sequence[DomainConversation] = (),
        *,
        actor: str = "api",
    ) -> RecordedRun:
        with session_scope(self.sessions) as session:
            return record_report(
                session,
                organization_id=self.organization_id,
                report=report,
                conversations=conversations,
                actor=actor,
            )

    def recent(self, limit: int | None = None) -> list[StoredRun]:
        with session_scope(self.sessions) as session:
            rows = _run_rows(session, self.organization_id, limit or DEFAULT_HYDRATE_LIMIT)
            return [_bundle(session, run) for run in rows]

    def list_runs(self, limit: int = DEFAULT_HYDRATE_LIMIT) -> list[StoredRunSummary]:
        with session_scope(self.sessions) as session:
            return [
                _summary_row(run)
                for run in _run_rows(session, self.organization_id, limit)
            ]

    def get(self, run_key: str) -> StoredRun | None:
        with session_scope(self.sessions) as session:
            run = find_run(session, self.organization_id, run_key)
            return None if run is None else _bundle(session, run)

    def report(self, run_key: str) -> dict[str, Any] | None:
        """The stored document only: a diff does not need the transcript."""
        with session_scope(self.sessions) as session:
            run = find_run(session, self.organization_id, run_key)
            if run is None or run.report is None:
                return None
            return dict(run.report)

    def find_summary(self, run_key: str) -> StoredRunSummary | None:
        with session_scope(self.sessions) as session:
            run = find_run(session, self.organization_id, run_key)
            return None if run is None else _summary_row(run)

    def count(self) -> int:
        with session_scope(self.sessions) as session:
            return (
                session.scalar(
                    select(func.count())
                    .select_from(EvaluationRun)
                    .where(EvaluationRun.organization_id == self.organization_id)
                )
                or 0
            )

    def reviews(self, *, include_decided: bool = False, limit: int = 200) -> list[ReviewItem]:
        with session_scope(self.sessions) as session:
            return list_reviews(
                session,
                self.organization_id,
                include_decided=include_decided,
                limit=limit,
            )

    def label(
        self,
        review_id: uuid.UUID,
        *,
        rating: int,
        reason_code: str | None = None,
        reviewer: str | None = None,
        note: str | None = None,
        provenance: str = "human",
    ) -> ReviewDecision:
        with session_scope(self.sessions) as session:
            return label_review(
                session,
                organization_id=self.organization_id,
                review_id=review_id,
                rating=rating,
                reason_code=reason_code,
                reviewer=reviewer,
                note=note,
                provenance=provenance,
            )

    def skip(
        self,
        review_id: uuid.UUID,
        *,
        reviewer: str | None = None,
        note: str | None = None,
    ) -> ReviewDecision:
        with session_scope(self.sessions) as session:
            return skip_review(
                session,
                organization_id=self.organization_id,
                review_id=review_id,
                reviewer=reviewer,
                note=note,
            )

    def status(self) -> dict[str, Any]:
        return {
            "organization": {"slug": self.slug, "id": str(self.organization_id)},
            "stored_runs": self.count(),
            "database": probe(self.settings),
        }

    def close(self) -> None:
        self.engine.dispose()


def _ensure_organization(sessions: sessionmaker[Session], slug: str) -> uuid.UUID:
    with session_scope(sessions) as session:
        existing = session.scalars(
            select(Organization).where(Organization.slug == slug)
        ).first()
        if existing is not None:
            return existing.organization_id
        organization = Organization(slug=slug, name=slug.replace("-", " ").title())
        session.add(organization)
        session.flush()
        return organization.organization_id


def _run_rows(session: Session, organization_id: uuid.UUID, limit: int) -> list[EvaluationRun]:
    return list(
        session.scalars(
            select(EvaluationRun)
            .where(EvaluationRun.organization_id == organization_id)
            .order_by(EvaluationRun.created_at.desc())
            .limit(limit)
        ).all()
    )


def _summary_row(run: EvaluationRun) -> StoredRunSummary:
    return StoredRunSummary(
        run_key=run.run_key,
        created_at=run.created_at.isoformat(timespec="seconds") if run.created_at else None,
        report=dict(run.report or {}),
        supersedes_run_key=run.supersedes_run_key,
    )


def _bundle(session: Session, run: EvaluationRun) -> StoredRun:
    order = {
        str(item.get("conversation_id")): index
        for index, item in enumerate((run.report or {}).get("conversations", []))
        if isinstance(item, dict)
    }
    rows = session.scalars(
        select(StoredConversation)
        .join(RunConversation, RunConversation.conversation_id == StoredConversation.conversation_id)
        .where(RunConversation.run_id == run.run_id)
    ).all()
    conversations = [
        conversation
        for conversation in (_domain(session, row) for row in rows)
        if conversation is not None
    ]
    conversations.sort(key=lambda item: order.get(item.conversation_id, len(order)))
    return StoredRun(
        run_key=run.run_key,
        created_at=run.created_at.isoformat(timespec="seconds") if run.created_at else None,
        report=dict(run.report or {}),
        conversations=tuple(conversations),
    )


def _domain(session: Session, row: StoredConversation) -> DomainConversation | None:
    """Rebuild the domain object. Returns None when no turns were stored: a report without turns
    can still be listed, but there is no transcript to show."""
    stored = session.scalars(
        select(StoredTurn)
        .where(StoredTurn.conversation_id == row.conversation_id)
        .order_by(StoredTurn.index)
    ).all()
    if not stored:
        return None
    turns = tuple(
        Turn(
            index=turn.index,
            role=Role(turn.role),
            text=turn.text,
            tool_name=turn.tool_name,
            retrieved_context=turn.retrieved_context,
            tool_payload=turn.tool_payload,
            latency_ms=turn.latency_ms,
            tokens=turn.tokens,
        )
        for turn in stored
    )
    return DomainConversation(
        conversation_id=row.external_id,
        turns=turns,
        source_ref=row.source_ref,
        agent_id=row.agent_id,
        agent_version=row.agent_version,
        intent=row.intent,
        metadata=dict(row.meta or {}),
        source=SourceKind(row.source_kind),
        platform_run_id=row.platform_run_id,
        platform_trace_id=row.platform_trace_id,
        feedback=row.feedback,
        reference_answer=row.reference_answer,
        started_at=row.started_at,
    )


__all__ = [
    "DEFAULT_HYDRATE_LIMIT",
    "ENV_HYDRATE_LIMIT",
    "ENV_ORGANIZATION_SLUG",
    "Persister",
    "StoredRun",
    "StoredRunSummary",
    "configure",
    "current",
    "current_error",
    "install",
]
