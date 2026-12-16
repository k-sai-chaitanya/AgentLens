"""`/v1` is open for development and closed except for health once a token is configured."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentlens.api.app import app
from agentlens.api.auth import ENV_API_TOKEN

CLIENT = TestClient(app)
TOKEN = "s3cret-token"


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_API_TOKEN, TOKEN)


def test_the_surface_is_open_when_no_token_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ENV_API_TOKEN, raising=False)

    assert CLIENT.get("/v1/profiles").status_code == 200


def test_a_missing_header_is_refused(configured: None) -> None:
    response = CLIENT.get("/v1/profiles")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_wrong_token_is_refused(configured: None) -> None:
    response = CLIENT.get("/v1/profiles", headers={"Authorization": "Bearer not-the-token"})

    assert response.status_code == 401


def test_the_token_must_arrive_as_bearer(configured: None) -> None:
    response = CLIENT.get("/v1/profiles", headers={"Authorization": f"Basic {TOKEN}"})

    assert response.status_code == 401


def test_the_configured_token_is_accepted(configured: None) -> None:
    response = CLIENT.get("/v1/profiles", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200


def test_health_stays_open_because_it_reports_not_serves(configured: None) -> None:
    response = CLIENT.get("/v1/health")

    assert response.status_code == 200


def test_the_write_surface_is_covered_too(configured: None) -> None:
    response = CLIENT.post("/v1/evaluations", json={"source": "sample"})

    assert response.status_code == 401


def test_an_upload_cannot_be_posted_without_the_token(configured: None) -> None:
    response = CLIENT.post("/v1/uploads", json={"name": "a.csv", "text": "turn,speaker\n1,user"})

    assert response.status_code == 401


def test_the_prototype_console_surface_is_not_covered(configured: None) -> None:
    """Documented boundary: `/api` is a development surface a browser cannot send a header to."""
    assert CLIENT.get("/api/health").status_code == 200
