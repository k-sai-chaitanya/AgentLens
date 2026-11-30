"""`/v1/health` says what is wrong with the database instead of hiding it."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentlens.api.app import app
from agentlens.store.settings import ENV_DATABASE_URL

CLIENT = TestClient(app)
#: Nothing listens here, and connect is refused immediately rather than timing out.
UNREACHABLE = "postgresql+psycopg://agentlens:agentlens@127.0.0.1:59999/agentlens"


def test_health_without_a_configured_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_DATABASE_URL, raising=False)

    response = CLIENT.get("/v1/health")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "degraded"
    assert body["database"]["configured"] is False
    assert body["database"]["reachable"] is False
    assert ENV_DATABASE_URL in body["database"]["error"]


def test_health_with_an_unreachable_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_DATABASE_URL, UNREACHABLE)
    monkeypatch.setenv("AGENTLENS_DB_CONNECT_TIMEOUT_SECONDS", "1")

    response = CLIENT.get("/v1/health")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "degraded"
    assert body["database"]["configured"] is True
    assert body["database"]["reachable"] is False
    assert body["database"]["error"]
    assert "agentlens:agentlens@" not in response.text
