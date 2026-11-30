"""The `/v1` read routes answer from the ledger and never cross an organization boundary."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from agentlens.api import persistence
from agentlens.api.app import app
from agentlens.api.persistence import ENV_ORGANIZATION_SLUG, Persister
from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.domain.rubric import load_rubrics
from agentlens.ingest import parse_text
from agentlens.pipeline.evaluate import evaluate
from agentlens.store.settings import ENV_DATABASE_URL, DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "golden" / "support_sample.txt"
CLIENT = TestClient(app)


@pytest.fixture(scope="module")
def persister(database: DatabaseSettings) -> Iterator[Persister]:
    previous = persistence.current()
    instance = persistence.configure(
        {ENV_DATABASE_URL: TEST_URL, ENV_ORGANIZATION_SLUG: "pytest-v1"}
    )
    assert instance is not None
    try:
        yield instance
    finally:
        instance.close()
        persistence.install(previous)


@pytest.fixture(scope="module")
def recorded(persister: Persister) -> tuple[dict[str, Any], str]:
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
    ).to_dict()
    persister.record(report, conversations)
    return report, report["run_key"]


def test_summary_reports_the_stored_run(recorded: tuple[dict[str, Any], str]) -> None:
    report, run_key = recorded

    body = CLIENT.get("/v1/summary").json()

    assert body["organization"]["slug"] == "pytest-v1"
    assert body["stored_runs"] >= 1
    assert body["latest"]["run_key"] == run_key
    assert body["latest"]["overall"] == report["score"]["overall"]
    assert body["latest"]["verdict"] == report["verdict"]["verdict"]


def test_evaluations_lists_newest_first_and_honours_the_limit(
    recorded: tuple[dict[str, Any], str],
) -> None:
    _, run_key = recorded

    body = CLIENT.get("/v1/evaluations?limit=1").json()

    assert body["count"] >= 1
    assert [run["run_key"] for run in body["runs"]] == [run_key]


def test_one_run_and_its_report_read_back(recorded: tuple[dict[str, Any], str]) -> None:
    report, run_key = recorded

    summary = CLIENT.get(f"/v1/evaluations/{run_key}").json()
    assert summary["run_key"] == run_key
    assert summary["profile"]["id"] == "support"
    assert summary["judge"]["name"] == "fake"

    assert CLIENT.get(f"/v1/evaluations/{run_key}/report").json() == report


def test_the_roster_and_a_transcript_are_served(recorded: tuple[dict[str, Any], str]) -> None:
    report, run_key = recorded
    expected = report["conversations"][0]["conversation_id"]

    roster = CLIENT.get(f"/v1/evaluations/{run_key}/conversations").json()["conversations"]
    assert [item["conversation_id"] for item in roster] == [
        item["conversation_id"] for item in report["conversations"]
    ]
    assert all(item["turns"] > 0 for item in roster)

    transcript = CLIENT.get(
        f"/v1/evaluations/{run_key}/conversations/{quote(expected, safe='')}"
    ).json()
    assert transcript["conversation_id"] == expected
    assert transcript["turns"][0]["role"] in {"user", "assistant", "system", "tool"}
    assert transcript["turns"][0]["display_text"]
    assert transcript["findings"] == report["conversations"][0]["findings"]


def test_unknown_keys_and_conversations_are_404(recorded: tuple[dict[str, Any], str]) -> None:
    _, run_key = recorded

    assert CLIENT.get("/v1/evaluations/does-not-exist").status_code == 404
    assert CLIENT.get("/v1/evaluations/does-not-exist/report").status_code == 404
    assert (
        CLIENT.get(f"/v1/evaluations/{run_key}/conversations/not-a-conversation").status_code == 404
    )


def test_another_organization_sees_nothing(
    persister: Persister,
    recorded: tuple[dict[str, Any], str],
) -> None:
    _, run_key = recorded
    other = persistence.configure(
        {ENV_DATABASE_URL: TEST_URL, ENV_ORGANIZATION_SLUG: "pytest-v1-other"}
    )
    assert other is not None
    try:
        assert CLIENT.get("/v1/evaluations").json()["count"] == 0
        assert CLIENT.get(f"/v1/evaluations/{run_key}").status_code == 404
    finally:
        other.close()
        persistence.install(persister)

def _wait_for_job(client: TestClient, job_id: str, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/v1/jobs/{job_id}").json()
        if body["status"] in {"done", "error"}:
            return body
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


def test_a_queued_run_is_executed_and_recorded(persister: Persister) -> None:
    response = CLIENT.post(
        "/v1/evaluations",
        json={"source": "sample", "judge": "fake", "max_conversations": 2},
    )

    assert response.status_code == 202
    queued = response.json()
    assert queued["status"] in {"queued", "running"}
    finished = _wait_for_job(CLIENT, queued["job_id"])

    assert finished["status"] == "done", finished
    assert finished["run_key"]
    assert finished["overall"] is not None
    stored = CLIENT.get(f"/v1/evaluations/{finished['run_key']}").json()
    assert stored["run_key"] == finished["run_key"]
    assert stored["sample_size"] == 2
    assert CLIENT.get(f"/v1/evaluations/{finished['run_key']}/report").status_code == 200


def test_an_idempotency_key_returns_the_same_job(persister: Persister) -> None:
    headers = {"Idempotency-Key": "pytest-idempotency-1"}
    body = {"source": "sample", "judge": "fake", "max_conversations": 1}

    first = CLIENT.post("/v1/evaluations", json=body, headers=headers)
    second = CLIENT.post("/v1/evaluations", json=body, headers=headers)

    assert first.json()["job_id"] == second.json()["job_id"]
    assert second.json()["idempotent"] is True
    assert _wait_for_job(CLIENT, first.json()["job_id"])["status"] == "done"


def test_bad_requests_are_refused_before_a_job_starts(persister: Persister) -> None:
    assert (
        CLIENT.post("/v1/evaluations", json={"source": "paste", "judge": "fake"}).status_code == 422
    )
    assert (
        CLIENT.post(
            "/v1/evaluations",
            json={"source": "sample", "judge": "fake", "profile": "does-not-exist"},
        ).status_code
        == 422
    )
    assert (
        CLIENT.post(
            "/v1/evaluations",
            json={"source": "sample", "judge": "fake", "max_conversations": 0},
        ).status_code
        == 422
    )


def test_an_unknown_job_is_404(persister: Persister) -> None:
    assert CLIENT.get("/v1/jobs/job-does-not-exist").status_code == 404
