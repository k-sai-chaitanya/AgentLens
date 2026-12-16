"""The inspect endpoint is the 'understand this file' step the console and /v1 clients call."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from agentlens.api.app import app

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"
CLIENT = TestClient(app)

ODD = (
    "Ticket ID,From,Body,Sent At,Bot Version\n"
    "T-1,Customer,My VPN drops every few minutes,01/09/2026 09:54,2.1\n"
    "T-1,Support Bot,Reinstall the GlobalConnect client,01/09/2026 09:55,2.1\n"
)


def _docx() -> bytes:
    document = Document()
    document.add_paragraph("Customer: My VPN keeps dropping every few minutes.")
    document.add_paragraph("Bot: Reinstall the GlobalConnect client and sign in again.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_an_odd_csv_is_detected_suggested_and_previewed() -> None:
    response = CLIENT.post("/api/inspect/file", json={"name": "tickets.csv", "text": ODD})

    assert response.status_code == 200
    body = response.json()
    assert body["detected"]["format"] == "csv"
    assert body["suggestion"]["source"] == "heuristic"
    assert body["suggestion"]["profile"]["role_map"]["Support Bot"] == "assistant"
    assert body["imported"]["conversations"] == 1
    assert body["preview"][0]["conversation_id"] == "T-1"
    assert body["preview"][0]["turns"][0]["role"] == "user"


def test_a_docx_is_inspected_through_base64() -> None:
    response = CLIENT.post(
        "/api/inspect/file",
        json={
            "name": "call.docx",
            "data_base64": base64.b64encode(_docx()).decode("ascii"),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["detected"]["format"] == "docx"
    assert body["imported"]["conversations"] == 1
    assert len(body["preview"][0]["turns"]) == 2


def test_a_named_profile_overrides_the_suggestion() -> None:
    response = CLIENT.post(
        "/api/inspect/file",
        json={
            "name": "support_sample.csv",
            "text": GOLDEN.read_text(encoding="utf-8"),
            "profile": "canonical-csv",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["profile_id"] == "canonical-csv"
    assert body["conversations"] == 4
    assert body["turns"] == 23


def test_upload_auto_maps_an_odd_csv() -> None:
    response = CLIENT.post(
        "/api/uploads",
        json={"name": "tickets.csv", "text": ODD, "auto": True},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["conversations"] == 1
    assert body["profile_id"] == "suggested-table"
    assert body["mapping_version"] == 1


def test_an_unknown_suffix_is_refused_with_415() -> None:
    response = CLIENT.post("/api/inspect/file", json={"name": "report.exe", "text": "MZ"})

    assert response.status_code == 415


def test_audio_is_refused_with_the_transcription_reason() -> None:
    response = CLIENT.post(
        "/api/inspect/file",
        json={
            "name": "call.mp3",
            "data_base64": base64.b64encode(b"ID3\x03\x00\x00\x00\x00\x00\x00").decode("ascii"),
        },
    )

    assert response.status_code == 400
    assert "audioTranscriptions" in response.json()["detail"]
