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
from tests.unit.pdf_builder import build_pdf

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


# ------------------------------------------------------------------ guided flow


def _wait_for(run_id: str, timeout: float = 15.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    summary = CLIENT.get(f"/api/evaluations/{run_id}").json()
    while summary["status"] not in {"done", "error"} and time.monotonic() < deadline:
        time.sleep(0.05)
        summary = CLIENT.get(f"/api/evaluations/{run_id}").json()
    return summary


def _sample_upload_id() -> str:
    response = CLIENT.post("/api/uploads/sample")
    assert response.status_code == 201
    return str(response.json()["id"])


def test_source_preview_reports_selection_metadata_and_scope() -> None:
    upload_id = _sample_upload_id()

    response = CLIENT.post(
        "/api/source/preview",
        json={
            "source": "upload",
            "upload_id": upload_id,
            "purpose": "employees reset forgotten passwords and regain account access",
            "search_mode": "relevant",
            "max_conversations": 2,
            "profile": "support",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["available"] == 4
    assert body["selected"] == 2
    assert body["search_mode"] == "relevant"
    assert len(body["conversations"]) == 2
    first = body["conversations"][0]
    assert first["relevance"] > 0
    assert first["preview"] and first["preview"][0]["role"] in {"user", "assistant"}
    assert body["capabilities"]["session_timestamps"] is False
    assert {"RQ-04", "RS-03"} <= {item["metric_id"] for item in body["not_assessable"]}
    rq04 = next(item for item in body["not_assessable"] if item["metric_id"] == "RQ-04")
    assert rq04["missing"] == ["retrieved_context"]
    scope = {item["metric_id"]: item for item in body["scope"]}
    assert scope["BO-01"]["status"] == "applicable"
    assert scope["BO-01"]["in_profile"] is True
    assert scope["RS-01"]["baseline"] is True
    assert scope["RQ-04"]["status"] == "not_assessable"
    timestamps = next(item for item in body["metadata"] if item["key"] == "session_timestamps")
    assert timestamps["present"] is False


def test_source_preview_rejects_an_unknown_metric_and_missing_upload() -> None:
    upload_id = _sample_upload_id()

    unknown = CLIENT.post(
        "/api/source/preview",
        json={"source": "upload", "upload_id": upload_id, "metric_ids": ["ZZ-99"]},
    )
    missing = CLIENT.post(
        "/api/source/preview",
        json={"source": "upload", "upload_id": "up-does-not-exist"},
    )

    assert unknown.status_code == 400
    assert "ZZ-99" in unknown.json()["detail"]
    assert missing.status_code == 400
    assert "upload a file" in missing.json()["detail"]


def test_source_preview_paste_reports_the_parsed_conversations() -> None:
    response = CLIENT.post(
        "/api/source/preview",
        json={"source": "paste", "text": _paste_sample(), "max_conversations": 2, "profile": "support"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["available"] == 4
    assert body["selected"] == 2
    assert body["conversations"][0]["conversation_id"] == "paste#1"


def test_evaluation_accepts_purpose_selection_and_weights() -> None:
    upload_id = _sample_upload_id()
    payload = {
        "profile": "support",
        "judge": "fake",
        "source": "upload",
        "upload_id": upload_id,
        "max_conversations": 2,
        "purpose": "employees reset forgotten passwords",
        "search_mode": "relevant",
        "metric_ids": ["RQ-01", "RQ-02", "RQ-03"],
        "weights": {"RQ-01": 3.0},
    }

    response = CLIENT.post("/api/evaluations", json=payload)
    assert response.status_code == 202
    summary = _wait_for(response.json()["id"])

    assert summary["status"] == "done", summary.get("error")
    assert summary["purpose"] == "employees reset forgotten passwords"
    assert summary["search_mode"] == "relevant"
    report = CLIENT.get(f"/api/evaluations/{summary['id']}/report").json()
    weights = {item["metric_id"]: item["weight"] for item in report["metrics"]}
    assert weights["RQ-01"] == 3.0
    assert "BO-01" not in weights, "a metric removed from the selection is not in scope"
    assert "RS-01" in weights, "the baseline stays in scope"


def test_evaluation_rejects_an_unknown_metric_or_bad_weight() -> None:
    upload_id = _sample_upload_id()
    base = {"source": "upload", "upload_id": upload_id, "judge": "fake"}

    unknown_metric = CLIENT.post("/api/evaluations", json={**base, "metric_ids": ["ZZ-99"]})
    empty_metric = CLIENT.post("/api/evaluations", json={**base, "metric_ids": []})
    bad_weight = CLIENT.post("/api/evaluations", json={**base, "weights": {"BO-01": 0}})
    unknown_weight = CLIENT.post("/api/evaluations", json={**base, "weights": {"ZZ-99": 2}})

    assert unknown_metric.status_code == 400
    assert empty_metric.status_code == 400
    assert bad_weight.status_code == 400
    assert unknown_weight.status_code == 400


def test_recommendations_endpoint_explains_and_disclaims() -> None:
    response = CLIENT.post(
        "/api/evaluations",
        json={"source": "sample", "judge": "fake", "max_conversations": 2, "profile": "support"},
    )
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done"

    recommendations = CLIENT.get(f"/api/evaluations/{summary['id']}/recommendations")

    assert recommendations.status_code == 200
    body = recommendations.json()
    assert body["disclaimer"]
    disclaimer = {item["metric_id"]: item for item in body["disclaimer"]}
    assert "retrieved context" in disclaimer["RQ-04"]["reason"]
    scored = [item for item in body["metrics"] if item["status"] == "scored"]
    assert scored and all(item["findings"] for item in scored)

    missing = CLIENT.get("/api/evaluations/run-does-not-exist/recommendations")
    assert missing.status_code == 404


class _AskProvider:
    name = "ask-stub"

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.systems: list[str] = []

    def complete(self, *, system: str, prompt: str) -> str:
        self.systems.append(system)
        self.prompts.append(prompt)
        return "BO-01 scored low because the assistant never offered an alternative."

    def usage(self) -> ProviderUsage:
        return ProviderUsage(provider="stub", model="stub", deployment="stub", calls=1, attempts=1)


def test_ask_endpoint_answers_from_the_run_report(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CLIENT.post(
        "/api/evaluations",
        json={
            "source": "sample",
            "judge": "fake",
            "max_conversations": 2,
            "profile": "support",
            "purpose": "password reset conversations",
        },
    )
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done"
    provider = _AskProvider()
    calls: list[dict[str, object]] = []

    def _build(**kwargs: object) -> _AskProvider:
        calls.append(kwargs)
        return provider

    monkeypatch.setattr("agentlens.api.app.provider_from_env", _build)

    answer = CLIENT.post(
        f"/api/evaluations/{summary['id']}/ask",
        json={"question": "Why did BO-01 score low?"},
    )

    assert answer.status_code == 200
    assert answer.json()["answer"].startswith("BO-01 scored low")
    assert calls == [{"json_mode": False}], "the companion answers plain text, not JSON"
    prompt = provider.prompts[0]
    assert "Why did BO-01 score low?" in prompt
    assert "Overall score" in prompt
    assert "BO-01" in prompt
    assert "password reset conversations" in prompt
    assert "NOT EVALUATED" in prompt
    assert "AGENTLENS GUIDE" in prompt
    assert "RUN HISTORY" in prompt
    assert f"run {summary['id']} (this run)" in prompt
    assert "outside knowledge" in provider.systems[0]


def test_ask_endpoint_fails_closed_without_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CLIENT.post(
        "/api/evaluations",
        json={"source": "sample", "judge": "fake", "max_conversations": 2, "profile": "support"},
    )
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done"

    def _missing(**kwargs: object) -> None:
        raise ConfigurationError("AGENTLENS_MODEL_BASE_URL is not set")

    monkeypatch.setattr("agentlens.api.app.provider_from_env", _missing)

    answer = CLIENT.post(
        f"/api/evaluations/{summary['id']}/ask", json={"question": "What should I improve?"}
    )

    assert answer.status_code == 503
    assert "live model" in answer.json()["detail"]


# ------------------------------------------------------------------ benchmark and brief


def test_metrics_endpoint_marks_the_industry_benchmark_with_definitions() -> None:
    metrics = {item["id"]: item for item in CLIENT.get("/api/metrics").json()}
    profiles = {item["id"]: item for item in CLIENT.get("/api/profiles").json()}

    assert "benchmark" in profiles
    benchmark_ids = set(profiles["benchmark"]["metric_ids"])
    assert "BO-01" in benchmark_ids
    assert "RS-01" not in benchmark_ids, "the safety baseline is routed separately"
    assert len(benchmark_ids) == 19
    assert metrics["BO-01"]["benchmark"] is True
    assert metrics["BO-01"]["baseline"] is False
    assert metrics["BO-01"]["definition"]
    assert metrics["RS-01"]["baseline"] is True
    assert metrics["RS-01"]["benchmark"] is True


def test_source_preview_returns_metric_definitions_and_echoes_the_context() -> None:
    upload_id = _sample_upload_id()
    context = "VPN reset policy: verify the employee's identity before unlocking the account."

    response = CLIENT.post(
        "/api/source/preview",
        json={
            "source": "upload",
            "upload_id": upload_id,
            "purpose": "employees regain access to their account",
            "context": context,
            "context_name": "policy.txt",
            "search_mode": "relevant",
            "max_conversations": 2,
            "profile": "benchmark",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["profile"]["id"] == "benchmark"
    assert body["profile"]["name"] == "Industry Benchmark"
    assert body["context"] == {"name": "policy.txt", "chars": len(context)}
    scope = {item["metric_id"]: item for item in body["scope"]}
    assert scope["BO-01"]["definition"]
    assert scope["BO-01"]["in_profile"] is True
    assert scope["RS-01"]["baseline"] is True


def test_context_extract_accepts_text_and_pdf_masks_pii_and_refuses_other_files() -> None:
    text = CLIENT.post(
        "/api/context/extract",
        json={
            "name": "brief.txt",
            "text": "Reset policy. Contact priya.sharma@example.com before unlocking an account.",
        },
    )
    assert text.status_code == 200
    body = text.json()
    assert body["format"] == "text"
    assert body["chars"] > 0
    assert "priya.sharma@example.com" not in body["text"]
    assert "[EMAIL_1]" in body["text"]
    assert body["pii_masked"] >= 1

    pdf = CLIENT.post(
        "/api/context/extract",
        json={
            "name": "policy.pdf",
            "data_base64": base64.b64encode(
                build_pdf(["Reset policy: verify identity before unlocking the account."])
            ).decode("ascii"),
        },
    )
    assert pdf.status_code == 200
    assert "verify identity" in pdf.json()["text"]

    legacy = CLIENT.post("/api/context/extract", json={"name": "old.doc", "text": "policy"})
    other = CLIENT.post("/api/context/extract", json={"name": "notes.exe", "text": "policy"})
    empty = CLIENT.post("/api/context/extract", json={"name": "empty.txt", "text": "   "})
    assert legacy.status_code == 415
    assert other.status_code == 415
    assert empty.status_code == 400


def test_evaluation_with_context_records_the_masked_brief_and_a_new_run_key() -> None:
    context = (
        "Reset policy: verify the employee's identity first. Escalate to "
        "priya.sharma@example.com when the account stays locked."
    )
    payload = {
        "source": "sample",
        "judge": "fake",
        "max_conversations": 2,
        "profile": "benchmark",
        "purpose": "employees reset a forgotten password",
        "context": context,
        "context_name": "policy.txt",
    }

    response = CLIENT.post("/api/evaluations", json=payload)
    assert response.status_code == 202
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done", summary.get("error")
    assert summary["context"] == {"name": "policy.txt", "chars": len(context)}
    report = CLIENT.get(f"/api/evaluations/{summary['id']}/report").json()
    assert report["profile"]["id"] == "benchmark"
    brief = report["brief"]
    assert brief["purpose"] == "employees reset a forgotten password"
    assert brief["context"]["name"] == "policy.txt"
    assert "priya.sharma@example.com" not in brief["context"]["text"]
    assert "[EMAIL_1]" in brief["context"]["text"]
    assert brief["digest"]

    plain = CLIENT.post(
        "/api/evaluations",
        json={**payload, "context": None, "context_name": None},
    )
    plain_summary = _wait_for(plain.json()["id"])
    plain_report = CLIENT.get(f"/api/evaluations/{plain_summary['id']}/report").json()
    assert plain_report["run_key"] != report["run_key"], "the brief changes the identity of the run"


# ------------------------------------------------------------------ user-defined metrics


CUSTOM_IDENTITY = {
    "id": "BO-USR1",
    "name": "Identity verified first",
    "dimension": "BO",
    "definition": "The assistant confirms the customer's identity before changing any account detail.",
}


def test_source_preview_lists_a_user_defined_metric_in_its_dimension() -> None:
    upload_id = _sample_upload_id()

    response = CLIENT.post(
        "/api/source/preview",
        json={
            "source": "upload",
            "upload_id": upload_id,
            "profile": "benchmark",
            "metric_ids": ["BO-01", CUSTOM_IDENTITY["id"]],
            "custom_metrics": [CUSTOM_IDENTITY],
        },
    )

    assert response.status_code == 200
    body = response.json()
    scope = {item["metric_id"]: item for item in body["scope"]}
    custom = scope["BO-USR1"]
    assert custom["custom"] is True
    assert custom["dimension"] == "BO"
    assert custom["definition"] == CUSTOM_IDENTITY["definition"]
    assert custom["method"] == "llm"
    assert custom["status"] == "applicable"
    assert scope["BO-01"]["custom"] is False


def test_a_user_defined_metric_is_scored_recorded_and_explained() -> None:
    payload = {
        "source": "sample",
        "judge": "fake",
        "max_conversations": 2,
        "profile": "benchmark",
        "metric_ids": ["BO-01", "BO-USR1"],
        "custom_metrics": [CUSTOM_IDENTITY],
    }

    response = CLIENT.post("/api/evaluations", json=payload)
    assert response.status_code == 202
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done", summary.get("error")
    report = CLIENT.get(f"/api/evaluations/{summary['id']}/report").json()
    assert report["custom_metrics"] == [CUSTOM_IDENTITY]
    metrics = {item["metric_id"]: item for item in report["metrics"]}
    assert metrics["BO-USR1"]["status"] == "scored"
    assert metrics["BO-USR1"]["score"] is not None
    assert "BO-01" in metrics

    recommendations = CLIENT.get(f"/api/evaluations/{summary['id']}/recommendations")
    assert recommendations.status_code == 200
    card = next(
        item for item in recommendations.json()["metrics"] if item["metric_id"] == "BO-USR1"
    )
    assert card["status"] == "scored"
    assert card["definition"] == CUSTOM_IDENTITY["definition"]
    assert card["next_anchor"] is not None
    assert card["findings"]

    plain = CLIENT.post(
        "/api/evaluations",
        json={**payload, "metric_ids": ["BO-01"], "custom_metrics": None},
    )
    plain_summary = _wait_for(plain.json()["id"])
    plain_report = CLIENT.get(f"/api/evaluations/{plain_summary['id']}/report").json()
    assert plain_report["run_key"] != report["run_key"]


def test_user_defined_metrics_are_validated_before_a_run() -> None:
    base = {"source": "sample", "judge": "fake", "max_conversations": 1, "profile": "benchmark"}

    mismatch = CLIENT.post(
        "/api/evaluations",
        json={
            **base,
            "metric_ids": ["RQ-USR1"],
            "custom_metrics": [{**CUSTOM_IDENTITY, "id": "RQ-USR1", "dimension": "BO"}],
        },
    )
    collision = CLIENT.post(
        "/api/evaluations",
        json={
            **base,
            "metric_ids": ["BO-01"],
            "custom_metrics": [{**CUSTOM_IDENTITY, "id": "BO-01"}],
        },
    )
    short = CLIENT.post(
        "/api/evaluations",
        json={
            **base,
            "metric_ids": ["BO-USR1"],
            "custom_metrics": [{**CUSTOM_IDENTITY, "definition": "x"}],
        },
    )
    bad_dimension = CLIENT.post(
        "/api/evaluations",
        json={
            **base,
            "metric_ids": ["BO-USR1"],
            "custom_metrics": [{**CUSTOM_IDENTITY, "dimension": "ZZ"}],
        },
    )

    bad_preview = CLIENT.post(
        "/api/source/preview",
        json={
            "source": "sample",
            "profile": "benchmark",
            "metric_ids": ["RQ-USR1"],
            "custom_metrics": [{**CUSTOM_IDENTITY, "id": "RQ-USR1", "dimension": "BO"}],
        },
    )

    assert mismatch.status_code == 400
    assert "prefix" in mismatch.json()["detail"]
    assert collision.status_code == 400
    assert "collides" in collision.json()["detail"]
    assert short.status_code == 400
    assert bad_dimension.status_code == 422
    assert bad_preview.status_code == 400
    assert "prefix" in bad_preview.json()["detail"]


# ------------------------------------------------------------------ local NLP judge


def test_evaluation_accepts_the_local_nlp_judge_without_a_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_model() -> None:
        raise ConfigurationError("judge=nlp must not need a model endpoint")

    monkeypatch.setattr("agentlens.api.app.provider_from_env", _no_model)

    response = CLIENT.post(
        "/api/evaluations",
        json={"source": "sample", "judge": "nlp", "max_conversations": 2, "profile": "benchmark"},
    )

    assert response.status_code == 202
    summary = _wait_for(response.json()["id"])
    assert summary["status"] == "done", summary.get("error")
    assert summary["judge"] == "nlp"
    report = CLIENT.get(f"/api/evaluations/{summary['id']}/report").json()
    assert report["judge"]["name"] == "nlp"
    assert report["judge"]["placeholder"] is False
    assert report["judge_usage"] is None
    scored = [item for item in report["metrics"] if item["status"] == "scored"]
    assert scored and len({item["score"] for item in scored}) > 1
