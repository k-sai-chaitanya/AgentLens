"""Diff routes: stored runs compare on `/v1`, in-memory runs compare on `/api`."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agentlens.api import persistence
from agentlens.api.app import app
from agentlens.api.persistence import ENV_ORGANIZATION_SLUG, Persister
from agentlens.store.settings import ENV_DATABASE_URL, DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)

CLIENT = TestClient(app)


def _report(
    run_key: str,
    overall: float,
    conversation_id: str,
    profile: str = "support",
) -> dict[str, Any]:
    return {
        "run_key": run_key,
        "created_at": "2026-11-30T12:00:00+00:00",
        "profile": {"id": profile, "version": 1},
        "judge": {"name": "fake", "families": ["quality"]},
        "mode": "passive",
        "sample_size": 1,
        "score": {"overall": overall, "coverage_pct": 80},
        "verdict": {"verdict": "INCONCLUSIVE"},
        "critical_failures": 0,
        "evidence": {"valid_pct": 100},
        "conversations": [
            {
                "conversation_id": conversation_id,
                "content_hash": (conversation_id.encode("utf-8").hex() * 4)[:64],
                "score": overall,
                "findings": [],
                "rejected": [],
                "not_assessable": [],
            }
        ],
        "metrics": [
            {
                "metric_id": "RQ-01",
                "name": "Resolution",
                "dimension": "RQ",
                "status": "scored",
                "score": overall,
            }
        ],
    }


@pytest.fixture(scope="module")
def persister(database: DatabaseSettings) -> Iterator[Persister]:
    previous = persistence.current()
    instance = persistence.configure(
        {ENV_DATABASE_URL: TEST_URL, ENV_ORGANIZATION_SLUG: "pytest-diff"}
    )
    assert instance is not None
    try:
        yield instance
    finally:
        instance.close()
        persistence.install(previous)


def test_two_stored_runs_diff_on_v1(persister: Persister) -> None:
    before_key = uuid.uuid4().hex[:16]
    after_key = uuid.uuid4().hex[:16]
    persister.record(_report(before_key, 40.0, f"c-{before_key}"))
    persister.record(_report(after_key, 55.0, f"c-{after_key}"))

    response = CLIENT.get(f"/v1/evaluations/{before_key}/diff/{after_key}")

    assert response.status_code == 200
    body = response.json()
    assert body["comparable"] is True
    assert body["delta"]["overall"] == 15.0
    assert body["before"]["run_key"] == before_key
    assert body["after"]["run_key"] == after_key


def test_a_profile_change_is_refused_with_reasons(persister: Persister) -> None:
    before_key = uuid.uuid4().hex[:16]
    after_key = uuid.uuid4().hex[:16]
    persister.record(_report(before_key, 40.0, f"c-{before_key}"))
    persister.record(_report(after_key, 40.0, f"c-{after_key}", profile="rag"))

    response = CLIENT.get(f"/v1/evaluations/{before_key}/diff/{after_key}")

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["message"] == "runs are not comparable"
    assert "profiles differ" in detail["reasons"][0]


def test_an_unknown_run_is_404(persister: Persister) -> None:
    key = uuid.uuid4().hex[:16]
    persister.record(_report(key, 40.0, f"c-{key}"))

    assert CLIENT.get(f"/v1/evaluations/{key}/diff/{'0' * 16}").status_code == 404
    assert CLIENT.get(f"/v1/evaluations/{'0' * 16}/diff/{key}").status_code == 404


def _finished_run(max_conversations: int) -> str:
    queued = CLIENT.post(
        "/api/evaluations",
        json={"source": "sample", "judge": "fake", "max_conversations": max_conversations},
    ).json()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        summary = CLIENT.get(f"/api/evaluations/{queued['id']}").json()
        if summary["status"] in {"done", "error"}:
            assert summary["status"] == "done", summary
            return queued["id"]
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_console_runs_diff_through_api(persister: Persister) -> None:
    first = _finished_run(2)
    second = _finished_run(2)

    response = CLIENT.get(f"/api/evaluations/{first}/diff/{second}")

    assert response.status_code == 200
    body = response.json()
    assert body["comparable"] is True
    assert body["delta"]["overall"] == 0.0
    assert {row["metric_id"] for row in body["metrics"]}
