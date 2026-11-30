"""`/api/system` describes the deployment without exposing the connection string."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from agentlens.api.app import app

CLIENT = TestClient(app)


def test_system_reports_the_ledger_shape() -> None:
    body = CLIENT.get("/api/system").json()

    assert body["version"]
    ledger = body["ledger"]
    assert {"configured", "error", "organization", "stored_runs", "database"} <= set(ledger)
    assert isinstance(body["session_runs"], int)
    assert isinstance(body["hydrated_runs"], int)


def test_system_never_returns_a_connection_password() -> None:
    body = CLIENT.get("/api/system").text

    assert "agentlens:agentlens@" not in body
    assert json.loads(body)["ledger"]["configured"] in (True, False)
