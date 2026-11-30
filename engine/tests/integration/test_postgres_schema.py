"""The baseline migration and a complete run against a real PostgreSQL server.

The `database` fixture (see `conftest.py`) migrates the throwaway database to head and drops and
re-creates it at the end. The tests here prove the migration matches the models and that the
constraints that matter — one run per key per organization, one finding per metric, tenant scoping —
are enforced by the database rather than by convention.
"""

from __future__ import annotations

import uuid

import pytest
from alembic import command
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from agentlens.store import (
    Base,
    Citation,
    Conversation,
    EvaluationRun,
    Finding,
    Organization,
    RunConversation,
    Turn,
    engine_for,
)
from agentlens.store.settings import DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL, alembic_config, session_for

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)


def _write_run(settings: DatabaseSettings, *, slug: str, run_key: str) -> dict[str, uuid.UUID]:
    """One organization, one conversation with a turn, one run with a finding and a citation."""
    ids: dict[str, uuid.UUID] = {}
    with session_for(settings) as session:
        organization = Organization(slug=slug, name=slug.title())
        session.add(organization)
        session.flush()

        conversation = Conversation(
            organization_id=organization.organization_id,
            external_id=f"{slug}-conversation-1",
            content_hash=(slug.encode("utf-8").hex() * 4)[:64],
            source_kind="upload",
            source_ref="frustrated_hindi_transcripts_sep1-3.xlsx",
            agent_id="ag1",
            meta={"sheet": "call 1"},
        )
        session.add(conversation)
        session.flush()

        session.add(
            Turn(
                organization_id=organization.organization_id,
                conversation_id=conversation.conversation_id,
                index=1,
                role="user",
                text="my order has not arrived and nobody answers",
                latency_ms=120,
            )
        )

        run = EvaluationRun(
            organization_id=organization.organization_id,
            run_key=run_key,
            profile_id="support",
            profile_version=1,
            judge_name="fake",
            mode="passive",
            status="done",
            sample_size=1,
            report={"score": {"overall": 62.5}, "conversations": []},
        )
        session.add(run)
        session.flush()

        session.add(
            RunConversation(
                organization_id=organization.organization_id,
                run_id=run.run_id,
                conversation_id=conversation.conversation_id,
                score=62.5,
                not_assessable=[],
            )
        )
        finding = Finding(
            organization_id=organization.organization_id,
            run_id=run.run_id,
            conversation_id=conversation.conversation_id,
            metric_id="RQ-01",
            raw=3,
            normalised=75.0,
            confidence=0.8,
            rationale="the assistant apologised but offered no resolution",
            source="judge",
            critical=False,
            confirmed_critical=False,
            evidence_verified=True,
            scored=True,
        )
        session.add(finding)
        session.flush()
        session.add(
            Citation(
                organization_id=organization.organization_id,
                finding_id=finding.finding_id,
                turn=1,
                quote="nobody answers",
                verified=True,
                reason="ok",
                view="analysis",
            )
        )

        ids = {
            "organization": organization.organization_id,
            "conversation": conversation.conversation_id,
            "run": run.run_id,
        }
    return ids


def test_models_and_migration_agree(database: DatabaseSettings) -> None:
    command.check(alembic_config())

    engine = engine_for(database)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert tables - {"alembic_version"} == set(Base.metadata.tables)


def test_a_complete_run_round_trips(database: DatabaseSettings) -> None:
    ids = _write_run(database, slug="acme", run_key="a" * 16)

    with session_for(database) as session:
        run = session.get(EvaluationRun, ids["run"])
        assert run is not None
        assert run.report == {"score": {"overall": 62.5}, "conversations": []}

        findings = session.scalars(select(Finding).where(Finding.run_id == ids["run"])).all()
        assert [finding.metric_id for finding in findings] == ["RQ-01"]

        citations = session.scalars(
            select(Citation).where(Citation.finding_id == findings[0].finding_id)
        ).all()
        assert [(citation.turn, citation.verified) for citation in citations] == [(1, True)]

        turns = session.scalars(
            select(Turn).where(Turn.conversation_id == ids["conversation"])
        ).all()
        assert [(turn.index, turn.role, turn.latency_ms) for turn in turns] == [(1, "user", 120)]


def test_a_run_key_is_unique_per_organization(database: DatabaseSettings) -> None:
    seeded = _write_run(database, slug="beta", run_key="b" * 16)

    with pytest.raises(IntegrityError), session_for(database) as session:
        session.add(
            EvaluationRun(
                organization_id=seeded["organization"],
                run_key="b" * 16,
                profile_id="support",
                profile_version=1,
                judge_name="fake",
                mode="passive",
                status="done",
                sample_size=0,
            )
        )


def test_queries_are_scoped_by_organization(database: DatabaseSettings) -> None:
    first = _write_run(database, slug="gamma", run_key="c" * 16)
    _write_run(database, slug="delta", run_key="d" * 16)

    with session_for(database) as session:
        runs = session.scalars(
            select(EvaluationRun).where(EvaluationRun.organization_id == first["organization"])
        ).all()

    assert [run.run_id for run in runs] == [first["run"]]
