"""The API's ledger link: record a finished run, read it back with its transcript, survive a restart."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from agentlens.api.persistence import ENV_ORGANIZATION_SLUG, Persister
from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.domain.conversation import Role
from agentlens.domain.rubric import load_rubrics
from agentlens.ingest import parse_text
from agentlens.pipeline.evaluate import evaluate
from agentlens.store.settings import ENV_DATABASE_URL, DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "golden" / "support_sample.txt"


@pytest.fixture(scope="module")
def persister(database: DatabaseSettings) -> Iterator[Persister]:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv(ENV_DATABASE_URL, TEST_URL)
        monkeypatch.setenv(ENV_ORGANIZATION_SLUG, "pytest-persist")
        instance = Persister.from_env()
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture(scope="module")
def evaluation() -> tuple[dict, tuple]:
    imported = parse_text(SAMPLE.read_text(encoding="utf-8"), source_ref=SAMPLE.name)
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
    return report.to_dict(), conversations


def test_a_run_is_recorded_and_reloaded_with_its_transcript(
    persister: Persister,
    evaluation: tuple[dict, tuple],
) -> None:
    report, conversations = evaluation

    recorded = persister.record(report, conversations)

    assert recorded.created is True
    assert persister.count() == 1

    stored = persister.recent(5)
    assert [item.run_key for item in stored] == [report["run_key"]]
    item = stored[0]
    assert item.report == report
    assert [conversation.conversation_id for conversation in item.conversations] == [
        conversation.conversation_id for conversation in conversations
    ]
    assert len(item.conversations[0].turns) == len(conversations[0].turns)
    assert item.conversations[0].turns[0].role is Role.USER
    assert item.conversations[0].turns[0].text == conversations[0].turns[0].text


def test_recording_again_is_idempotent_across_processes(
    persister: Persister,
    evaluation: tuple[dict, tuple],
) -> None:
    report, conversations = evaluation

    again = persister.record(report, conversations)
    assert again.created is False
    assert persister.count() == 1


def test_a_new_process_sees_the_stored_run(
    persister: Persister,
    evaluation: tuple[dict, tuple],
) -> None:
    report, conversations = evaluation
    persister.record(report, conversations)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv(ENV_DATABASE_URL, TEST_URL)
        monkeypatch.setenv(ENV_ORGANIZATION_SLUG, "pytest-persist")
        restarted = Persister.from_env()
        try:
            assert restarted.organization_id == persister.organization_id
            stored = restarted.recent(5)
            assert [item.run_key for item in stored] == [report["run_key"]]
        finally:
            restarted.close()


def test_status_reports_the_database_and_the_run_count(persister: Persister) -> None:
    status = persister.status()

    assert status["organization"]["slug"] == "pytest-persist"
    assert status["stored_runs"] >= 1
    assert status["database"]["reachable"] is True
    assert status["database"]["server_version"]
