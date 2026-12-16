"""The source controls cap the evaluation, not the import; the platform pull is bounded and read-only."""

from __future__ import annotations

import base64
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentlens.api.app import EvaluationRequest, _create_run, _load_source, app
from agentlens.api.platform import conversations as platform_conversations
from agentlens.api.platform import list_agents
from agentlens.domain.config import ConfigurationError
from agentlens.ingest import IngestError
from agentlens.judges.base import ProviderError, ProviderUsage

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"
CLIENT = TestClient(app)


def _golden() -> str:
    return GOLDEN.read_text(encoding="utf-8")


def _paste_sample() -> str:
    return CLIENT.get("/api/sample").json()["text"]


def test_sample_size_slices_the_sample_instead_of_rejecting_it() -> None:
    request = EvaluationRequest(profile="support", source="sample", max_conversations=1)

    conversations = _load_source(request)

    assert len(conversations) == 1


def test_sample_size_defaults_to_the_whole_sample() -> None:
    request = EvaluationRequest(profile="support", source="sample")

    conversations = _load_source(request)

    assert len(conversations) > 1


def test_platform_registry_reports_agent_availability() -> None:
    agents = {agent["id"]: agent for agent in list_agents()}

    assert agents["ag1"]["status"] == "ready"
    assert agents["ag1"]["conversations"] == 4
    assert agents["ag2"]["name"] == "HR Policy Assistant"
    assert agents["ag6"]["status"] == "blocked"
    assert agents["ag7"]["status"] == "empty"
    assert {agent["status"] for agent in agents.values()} == {"ready", "blocked", "empty"}


def test_platform_source_loads_only_the_requested_slice() -> None:
    request = EvaluationRequest(
        profile="support",
        source="platform",
        platform_agent_id="ag1",
        max_conversations=2,
    )

    conversations = _load_source(request)

    assert [conversation.conversation_id for conversation in conversations] == [
        "PLT-1042",
        "PLT-0877",
    ]
    assert all(conversation.agent_id == "ag1" for conversation in conversations)


def test_platform_source_keeps_the_recorded_agent_metadata() -> None:
    conversations = platform_conversations("ag2", 1)

    assert conversations[0].agent_id == "ag2"
    assert conversations[0].agent_version == "2.1"


def test_platform_run_requires_an_agent() -> None:
    with pytest.raises(ConfigurationError, match="choose a platform agent"):
        _create_run(EvaluationRequest(profile="support", source="platform"))


def test_platform_run_rejects_an_agent_without_opt_in() -> None:
    with pytest.raises(ConfigurationError, match="not opted in"):
        _create_run(
            EvaluationRequest(
                profile="support",
                source="platform",
                platform_agent_id="ag6",
            )
        )


def test_platform_conversations_reject_an_agent_with_no_recordings() -> None:
    with pytest.raises(IngestError, match="no recorded conversations"):
        platform_conversations("ag7", 2)


def test_sample_endpoint_renders_the_golden_dataset_as_paste_text() -> None:
    response = CLIENT.get("/api/sample")

    assert response.status_code == 200
    body = response.json()
    assert body["conversations"] == 4
    assert body["turns"] == 23
    assert body["text"].startswith("User: I can't log in")
    assert "\n\n---\n\n" in body["text"]


def test_inspect_endpoint_uses_the_real_paste_parser() -> None:
    response = CLIENT.post("/api/inspect", json={"text": _paste_sample()})

    assert response.status_code == 200
    body = response.json()
    assert body["conversations"] == 4
    assert body["turns"] == 23
    assert body["excluded"] == 0
    assert body["blocked"] is False


def test_inspect_endpoint_returns_zeros_for_empty_text() -> None:
    response = CLIENT.post("/api/inspect", json={"text": "   "})

    assert response.status_code == 200
    assert response.json()["conversations"] == 0


def test_upload_endpoint_parses_csv_and_keeps_it_for_the_run() -> None:
    response = CLIENT.post(
        "/api/uploads",
        json={"name": "support_sample.csv", "text": _golden()},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["conversations"] == 4
    assert body["turns"] == 23
    assert body["format"] == "csv"
    assert body["blocked"] is False
    assert body["id"].startswith("up-")

    request = EvaluationRequest(
        profile="support",
        source="upload",
        upload_id=body["id"],
        max_conversations=2,
    )
    conversations = _load_source(request)
    assert [conversation.conversation_id for conversation in conversations] == ["c-1042", "c-0877"]


def test_upload_endpoint_refuses_an_unreadable_pdf() -> None:
    response = CLIENT.post(
        "/api/uploads",
        json={
            "name": "incident_report.pdf",
            "data_base64": base64.b64encode(b"%PDF-1.7 sample").decode("ascii"),
        },
    )

    assert response.status_code == 400
    assert "not a readable PDF" in response.json()["detail"]


def test_upload_endpoint_reports_a_blocked_import() -> None:
    text = (
        "User: How do I reset my password?\n"
        "Assistant: Use the self-service portal.\n"
        "---\n"
        "this chunk has no speaker\n"
        "---\n"
        "neither does this one\n"
    )
    response = CLIENT.post("/api/uploads", json={"name": "mixed.txt", "text": text})

    assert response.status_code == 201
    body = response.json()
    assert body["conversations"] == 1
    assert body["excluded"] == 2
    assert body["blocked"] is True

    with pytest.raises(ConfigurationError, match="import blocked"):
        _create_run(EvaluationRequest(profile="support", source="upload", upload_id=body["id"]))


def test_sample_upload_endpoint_uses_the_golden_file_through_the_upload_path() -> None:
    response = CLIENT.post("/api/uploads/sample")

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "support_sample.csv"
    assert body["conversations"] == 4


def test_platform_preview_reports_the_bounded_slice() -> None:
    response = CLIENT.post(
        "/api/platform/preview",
        json={"agent_id": "ag1", "max_conversations": 2},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["agent"]["id"] == "ag1"
    assert body["conversations"] == 2
    assert body["turns"] > 0
    assert body["reason"] is None


def test_platform_preview_explains_a_range_outside_the_recording() -> None:
    response = CLIENT.post(
        "/api/platform/preview",
        json={
            "agent_id": "ag1",
            "start_date": "2030-01-01",
            "end_date": "2030-01-02",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["conversations"] == 0
    assert "before the selected From date" in body["reason"]


def test_platform_preview_rejects_a_blocked_agent() -> None:
    response = CLIENT.post("/api/platform/preview", json={"agent_id": "ag6"})

    assert response.status_code == 400
    assert "not opted in" in response.json()["detail"]


def test_platform_run_rejects_a_range_outside_the_recording() -> None:
    with pytest.raises(ConfigurationError, match="before the selected From date"):
        _create_run(
            EvaluationRequest(
                profile="support",
                source="platform",
                platform_agent_id="ag1",
                platform_from=date(2030, 1, 1),
                platform_to=date(2030, 1, 2),
            )
        )

class _ProbeProvider:
    name = "probe"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def complete(self, *, system: str, prompt: str) -> str:
        if self.fail:
            raise ProviderError("ProxyError: 504 Unknown Host")
        return '{"ok": true}'

    def usage(self) -> ProviderUsage:
        return ProviderUsage(
            provider="azure",
            model="gpt-5.6-sol",
            deployment="gpt-5.6-sol",
            calls=1,
            attempts=1,
            prompt_tokens=9,
            completion_tokens=3,
        )


def test_model_test_reports_reachability(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentlens.api.app.provider_from_env", lambda: _ProbeProvider())

    response = CLIENT.post("/api/model/test")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["usage"]["model"] == "gpt-5.6-sol"


def test_model_test_reports_the_transport_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "agentlens.api.app.provider_from_env", lambda: _ProbeProvider(fail=True)
    )

    response = CLIENT.post("/api/model/test")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "504" in body["error"]
