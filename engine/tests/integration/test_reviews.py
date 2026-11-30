"""Reviews and labels: a rejected finding becomes a queued decision, and a decision is final."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agentlens.api import persistence
from agentlens.api.app import app
from agentlens.api.persistence import ENV_ORGANIZATION_SLUG, Persister
from agentlens.store import AuditEntry, Label, Review
from agentlens.store.settings import ENV_DATABASE_URL, DatabaseSettings
from tests.integration.support import SKIP_REASON, TEST_URL, session_for

pytestmark = pytest.mark.skipif(not TEST_URL, reason=SKIP_REASON)

CLIENT = TestClient(app)
REASON = "quote does not appear in turn 1"


def _report(run_key: str, conversation_id: str) -> dict[str, Any]:
    return {
        "run_key": run_key,
        "created_at": "2026-11-30T12:00:00+00:00",
        "profile": {"id": "support", "version": 1},
        "judge": {"name": "llm", "families": ["quality"]},
        "mode": "passive",
        "sample_size": 1,
        "score": {"overall": 50.0, "coverage_pct": 80},
        "verdict": {"verdict": "INCONCLUSIVE"},
        "critical_failures": 0,
        "evidence": {"judge_findings": 1, "valid": 0, "valid_pct": 0},
        "conversations": [
            {
                "conversation_id": conversation_id,
                "content_hash": (conversation_id.encode("utf-8").hex() * 4)[:64],
                "score": 50.0,
                "findings": [],
                "rejected": [
                    {
                        "metric_id": "RQ-01",
                        "raw": 2,
                        "normalised": 50.0,
                        "confidence": 0.55,
                        "rationale": "the judge claimed the agent ignored the request",
                        "source": "judge",
                        "critical": False,
                        "confirmed_critical": False,
                        "evidence_verified": False,
                        "scored": False,
                        "citations": [
                            {
                                "turn": 1,
                                "quote": "a quote that is not in the transcript",
                                "verified": False,
                                "reason": REASON,
                                "view": "analysis",
                            }
                        ],
                    }
                ],
                "not_assessable": [],
            }
        ],
    }


@pytest.fixture(scope="module")
def persister(database: DatabaseSettings) -> Iterator[Persister]:
    previous = persistence.current()
    instance = persistence.configure(
        {ENV_DATABASE_URL: TEST_URL, ENV_ORGANIZATION_SLUG: "pytest-reviews"}
    )
    assert instance is not None
    try:
        yield instance
    finally:
        instance.close()
        persistence.install(previous)


@pytest.fixture()
def review_id(persister: Persister) -> str:
    run_key = uuid.uuid4().hex[:16]
    persister.record(_report(run_key, f"c-{run_key}"))
    queue = CLIENT.get("/v1/reviews").json()
    return next(item["review_id"] for item in queue if item["run_key"] == run_key)


def test_an_open_review_carries_the_rejected_claim(review_id: str) -> None:
    queue = CLIENT.get("/v1/reviews").json()
    item = next(entry for entry in queue if entry["review_id"] == review_id)

    assert item["status"] == "open"
    assert item["metric_id"] == "RQ-01"
    assert item["reason"] == REASON
    assert item["raw"] == 2
    assert item["confidence"] == pytest.approx(0.55)
    assert item["rationale"].startswith("the judge claimed")
    assert item["evidence_verified"] is False
    assert item["rating"] is None


def test_a_label_is_recorded_and_cannot_be_replaced(
    persister: Persister,
    review_id: str,
) -> None:
    response = CLIENT.post(
        f"/v1/reviews/{review_id}/label",
        json={"rating": 3, "reason_code": "agree_with_rubric", "reviewer": "qa@example.com"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "labeled"
    assert body["rating"] == 3
    assert body["provenance"] == "human"

    with session_for(persister.settings) as session:
        labels = session.scalars(
            select(Label).where(Label.review_id == uuid.UUID(review_id))
        ).all()
        assert [(label.rating, label.reason_code, label.provenance) for label in labels] == [
            (3, "agree_with_rubric", "human")
        ]
        audit = session.scalar(
            select(func.count())
            .select_from(AuditEntry)
            .where(
                AuditEntry.entity_id == review_id,
                AuditEntry.action == "review.labeled",
            )
        )
        assert audit == 1

    again = CLIENT.post(f"/v1/reviews/{review_id}/label", json={"rating": 4})
    assert again.status_code == 409


def test_the_console_marks_a_review_as_skipped(review_id: str) -> None:
    response = CLIENT.post(f"/api/reviews/{review_id}/reviewed")

    assert response.status_code == 200
    assert response.json()["status"] == "skipped"

    open_ids = {item["id"] for item in CLIENT.get("/api/reviews").json()}
    assert review_id not in open_ids

    decided = {item["id"] for item in CLIENT.get("/api/reviews?include_reviewed=true").json()}
    assert review_id in decided
    item = next(
        entry
        for entry in CLIENT.get("/api/reviews?include_reviewed=true").json()
        if entry["id"] == review_id
    )
    assert item["run_id"].startswith("db-")
    assert item["status"] == "skipped"


def test_a_rating_outside_the_scale_is_refused(review_id: str) -> None:
    assert CLIENT.post(f"/v1/reviews/{review_id}/label", json={"rating": 5}).status_code == 422


def test_unknown_reviews_are_404(review_id: str) -> None:
    assert CLIENT.post(f"/api/reviews/{uuid.uuid4()}/reviewed").status_code == 404
    assert CLIENT.post("/api/reviews/not-a-uuid/reviewed").status_code == 404
    assert (
        CLIENT.post(f"/v1/reviews/{uuid.uuid4()}/label", json={"rating": 2}).status_code == 404
    )


def test_reviews_belong_to_the_run_that_produced_them(persister: Persister) -> None:
    run_key = uuid.uuid4().hex[:16]
    persister.record(_report(run_key, f"c-{run_key}"))

    with session_for(persister.settings) as session:
        rows = session.scalars(
            select(Review).where(Review.organization_id == persister.organization_id)
        ).all()
        assert rows
        assert {row.metric_id for row in rows} == {"RQ-01"}
        assert {row.status for row in rows} <= {"open", "labeled", "skipped"}
