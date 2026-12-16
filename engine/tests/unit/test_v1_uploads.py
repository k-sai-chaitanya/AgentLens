"""`/v1` parses a file once and evaluates it by id, without making the file part of the ledger."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agentlens.api import uploads
from agentlens.api.app import app
from agentlens.api.v1 import EvaluationRequest, _conversations

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"
CLIENT = TestClient(app)


def _csv() -> str:
    return GOLDEN.read_text(encoding="utf-8")


def test_upload_is_parsed_and_summarised_without_a_database() -> None:
    response = CLIENT.post("/v1/uploads", json={"name": "sample.csv", "text": _csv()})

    assert response.status_code == 201
    body = response.json()
    assert body["id"].startswith("up-")
    assert body["name"] == "sample.csv"
    assert body["format"] == "csv"
    assert body["conversations"] == 4
    assert body["blocked"] is False


def test_sample_upload_uses_the_same_path_a_caller_does() -> None:
    response = CLIENT.post("/v1/uploads/sample")

    assert response.status_code == 201
    assert response.json()["format"] == "csv"
    assert response.json()["conversations"] == 4


def test_a_suffix_outside_the_allow_list_names_what_is_accepted() -> None:
    response = CLIENT.post("/v1/uploads", json={"name": "call.exe", "text": "not a transcript"})

    assert response.status_code == 422
    assert "not accepted" in response.json()["detail"]


def test_audio_is_refused_with_the_reason_no_transcription_provider_is_configured() -> None:
    response = CLIENT.post(
        "/v1/uploads",
        json={
            "name": "call.mp3",
            "data_base64": base64.b64encode(b"ID3\x03\x00\x00\x00\x00\x00\x00").decode("ascii"),
        },
    )

    assert response.status_code == 422
    assert "audioTranscriptions" in response.json()["detail"]


def test_a_binary_source_must_arrive_as_base64() -> None:
    response = CLIENT.post("/v1/uploads", json={"name": "batch.xlsx", "text": "Turn,Speaker"})

    assert response.status_code == 422
    assert "base64" in response.json()["detail"]


def test_invalid_base64_is_refused() -> None:
    response = CLIENT.post(
        "/v1/uploads", json={"name": "batch.xlsx", "data_base64": "not base64!!"}
    )

    assert response.status_code == 422
    assert "base64" in response.json()["detail"]


def test_an_upload_becomes_the_run_source() -> None:
    entry = uploads.store("sample.csv", _csv())

    conversations = _conversations(
        EvaluationRequest(source="upload", upload_id=entry.id, max_conversations=2)
    )

    assert len(conversations) == 2


def test_an_unknown_upload_id_is_refused_before_a_run_starts() -> None:
    with pytest.raises(HTTPException) as caught:
        _conversations(EvaluationRequest(source="upload", upload_id="up-missing"))

    assert caught.value.status_code == 422
    assert "upload" in str(caught.value.detail)
