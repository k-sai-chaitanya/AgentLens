"""`/v1/profiles` and `/v1/metrics` describe the packaged configuration; no database is involved."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agentlens.api.app import app

CLIENT = TestClient(app)


def test_profiles_lists_the_packaged_profiles() -> None:
    body = CLIENT.get("/v1/profiles").json()

    ids = {item["id"] for item in body}
    assert {"support", "rag", "tool", "general"} <= ids

    support = next(item for item in body if item["id"] == "support")
    assert support["version"] >= 1
    assert support["min_sample"] > 0
    assert support["metrics"] > 0
    assert support["dimensions"]


def test_metrics_lists_the_catalogue() -> None:
    body = CLIENT.get("/v1/metrics").json()

    assert len(body) > 20
    assert {"id", "dimension", "method", "critical", "requires"} <= set(body[0])
    assert [item["id"] for item in body] == sorted(item["id"] for item in body)
