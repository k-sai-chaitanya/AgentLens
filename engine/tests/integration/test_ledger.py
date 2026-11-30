"""Recording a report: idempotent by run key, never edited, corrections supersede.

These tests run a real evaluation with the fake judge and store it, so the projection in the ledger
is compared against the document the CLI would have written — not against a hand-built fixture that
could drift from the engine.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.domain.conversation import Conversation
from agentlens.domain.rubric import load_rubrics
from agentlens.ingest import parse_csv
from agentlens.pipeline.evaluate import evaluate
from agentlens.store import (
    AuditEntry,
    Citation,
    EvaluationRun,
    Finding,
    Organization,
    RejectedFinding,
    RunConversation,
    Turn,
    find_run,
    load_report,
    record_report,
)
from agentlens.store import (
    Conversation as StoredConversation,
)
from agentlens.store.ledger import LedgerError
from agentlens.store.settings import DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL, session_for

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"
Evaluation = tuple[dict[str, Any], tuple[Conversation, ...]]


@pytest.fixture(scope="module")
def evaluation() -> Iterator[Evaluation]:
    imported = parse_csv(SAMPLE.read_text(encoding="utf-8"), source_ref=SAMPLE.name)
    conversations = tuple(imported.conversations)
    catalogue = load_catalogue()
    report = evaluate(
        conversations,
        profile=load_profile("support", catalogue),
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=load_rubrics(),
        judge_name="fake",
        provider=None,
    )
    yield report.to_dict(), conversations


def _organization(settings: DatabaseSettings, slug: str) -> uuid.UUID:
    with session_for(settings) as session:
        organization = Organization(slug=slug, name=slug.title())
        session.add(organization)
        session.flush()
        return organization.organization_id


def _count(session: Session, model: Any, *conditions: Any) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def test_a_recorded_report_reads_back_unchanged(
    database: DatabaseSettings,
    evaluation: Evaluation,
) -> None:
    report, conversations = evaluation
    organization_id = _organization(database, "ledger-roundtrip")

    with session_for(database) as session:
        recorded = record_report(
            session,
            organization_id=organization_id,
            report=report,
            conversations=conversations,
        )

    assert recorded.created is True
    assert recorded.run_key == report["run_key"]

    with session_for(database) as session:
        assert load_report(session, organization_id, report["run_key"]) == report

        run = find_run(session, organization_id, report["run_key"])
        assert run is not None
        assert run.status == "done"
        assert run.profile_id == "support"
        assert run.judge_name == "fake"
        assert run.sample_size == len(conversations)
        assert run.supersedes_run_key is None

        expected_findings = sum(len(item["findings"]) for item in report["conversations"])
        expected_rejected = sum(len(item["rejected"]) for item in report["conversations"])
        assert _count(session, Finding, Finding.run_id == run.run_id) == expected_findings
        assert (
            _count(session, RejectedFinding, RejectedFinding.run_id == run.run_id)
            == expected_rejected
        )
        # A fresh organization has no other citations, so the tenant filter is exact here.
        expected_citations = sum(
            len(finding["citations"])
            for item in report["conversations"]
            for finding in item["findings"] + item["rejected"]
        )
        assert (
            _count(session, Citation, Citation.organization_id == organization_id)
            == expected_citations
        )

        roster = session.scalars(
            select(RunConversation).where(RunConversation.run_id == run.run_id)
        ).all()
        assert len(roster) == len(conversations)
        stored = set(
            session.scalars(
                select(StoredConversation.conversation_id).where(
                    StoredConversation.organization_id == organization_id
                )
            ).all()
        )
        assert {item.conversation_id for item in roster} == stored
        assert _count(session, Turn, Turn.organization_id == organization_id) == sum(
            len(item.turns) for item in conversations
        )


def test_recording_the_same_key_twice_writes_nothing_new(
    database: DatabaseSettings,
    evaluation: Evaluation,
) -> None:
    report, conversations = evaluation
    organization_id = _organization(database, "ledger-idempotent")

    with session_for(database) as session:
        first = record_report(
            session, organization_id=organization_id, report=report, conversations=conversations
        )
    with session_for(database) as session:
        second = record_report(
            session, organization_id=organization_id, report=report, conversations=conversations
        )

    assert first.created is True
    assert second.created is False
    assert second.run_id == first.run_id

    with session_for(database) as session:
        runs = session.scalars(
            select(EvaluationRun).where(
                EvaluationRun.organization_id == organization_id,
                EvaluationRun.run_key == report["run_key"],
            )
        ).all()
        assert len(runs) == 1
        assert _count(session, AuditEntry, AuditEntry.entity_id == str(first.run_id)) == 1


def test_a_correction_supersedes_without_touching_the_original(
    database: DatabaseSettings,
    evaluation: Evaluation,
) -> None:
    report, conversations = evaluation
    organization_id = _organization(database, "ledger-supersede")

    with session_for(database) as session:
        record_report(
            session, organization_id=organization_id, report=report, conversations=conversations
        )

    correction = copy.deepcopy(report)
    correction["run_key"] = f"{report['run_key']}-fix"
    correction["score"] = {**(report.get("score") or {}), "overall": 77.0}

    with session_for(database) as session:
        fixed = record_report(
            session,
            organization_id=organization_id,
            report=correction,
            conversations=conversations,
            supersedes_run_key=report["run_key"],
            actor="reviewer@example.com",
        )

    assert fixed.created is True
    assert fixed.supersedes_run_key == report["run_key"]

    with session_for(database) as session:
        original_row = find_run(session, organization_id, report["run_key"])
        fixed_row = find_run(session, organization_id, correction["run_key"])
        assert original_row is not None and fixed_row is not None
        assert original_row.report == report
        assert fixed_row.report == correction
        assert fixed_row.supersedes_run_key == report["run_key"]


def test_unknown_tenants_and_supersede_targets_are_refused(
    database: DatabaseSettings,
    evaluation: Evaluation,
) -> None:
    report, conversations = evaluation
    organization_id = _organization(database, "ledger-refusals")

    with session_for(database) as session, pytest.raises(LookupError):
        record_report(
            session,
            organization_id=uuid.uuid4(),
            report=report,
            conversations=conversations,
        )

    with session_for(database) as session, pytest.raises(LedgerError):
        record_report(
            session,
            organization_id=organization_id,
            report=report,
            conversations=conversations,
            supersedes_run_key="0" * 16,
        )
