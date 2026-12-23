"""The Responses API path used by the private gpt-5.6-sol endpoint."""

from __future__ import annotations

import json

import httpx
import pytest

from agentlens.domain.config import load_catalogue
from agentlens.domain.conversation import Conversation, Role, Turn
from agentlens.domain.rubric import load_rubrics
from agentlens.ingest.mask import mask
from agentlens.judges.base import ProviderError
from agentlens.judges.llm import LLMJudge
from agentlens.judges.provider_openai import OpenAICompatibleProvider, provider_from_env
from agentlens.judges.provider_responses import ResponsesProvider

ENV = {
    "AGENTLENS_MODEL_KIND": "azure",
    "AGENTLENS_MODEL_BASE_URL": (
        "https://example.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview"
    ),
    "AGENTLENS_MODEL_API_KEY": "test-key",
    "AGENTLENS_MODEL_DEPLOYMENT": "gpt-5.6-sol",
    "AGENTLENS_MODEL_API_VERSION": "2024-12-01-preview",
    "AGENTLENS_MODEL_TOKEN_PARAM": "max_completion_tokens",
    "AGENTLENS_MODEL_JSON_MODE": "1",
}


def _provider(handler) -> ResponsesProvider:
    provider = provider_from_env(env=ENV, transport=httpx.MockTransport(handler))
    assert isinstance(provider, ResponsesProvider)
    return provider


def test_the_responses_url_selects_the_responses_provider() -> None:
    provider = _provider(
        lambda request: httpx.Response(
            200,
            json={
                "model": "gpt-5.6-sol",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"ok": true}'}],
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )
    )

    assert provider.complete(system="system", prompt="prompt") == '{"ok": true}'
    usage = provider.usage()
    assert usage.prompt_tokens == 10
    assert usage.completion_tokens == 5
    assert usage.deployment == "gpt-5.6-sol"


def test_the_request_uses_instructions_input_and_max_output_tokens() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = request.url.query.decode()
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"output": [{"type": "output_text", "text": "hello"}]},
        )

    _provider(handler).complete(system="you are a judge", prompt="score this")

    body = seen["body"]
    assert isinstance(body, dict)
    assert body["model"] == "gpt-5.6-sol"
    assert body["instructions"] == "you are a judge"
    assert body["input"] == "score this"
    assert body["max_output_tokens"] == 4000
    assert body["text"] == {"format": {"type": "json_object"}}
    assert seen["path"] == "/openai/responses"
    assert "api-version=2025-04-01-preview" in seen["query"]


def test_json_mode_can_be_overridden_for_plain_text_answers() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"output": [{"type": "output_text", "text": "plain answer"}]})

    provider = provider_from_env(env=ENV, transport=httpx.MockTransport(handler), json_mode=False)

    assert provider.complete(system="s", prompt="p") == "plain answer"
    body = seen["body"]
    assert isinstance(body, dict)
    assert "text" not in body


def test_a_resource_root_appends_the_responses_path() -> None:
    env = dict(ENV)
    env["AGENTLENS_MODEL_BASE_URL"] = "https://example.cognitiveservices.azure.com"
    env["AGENTLENS_MODEL_API"] = "responses"
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"output": [{"type": "output_text", "text": "ok"}]})

    provider = provider_from_env(env=env, transport=httpx.MockTransport(handler))
    assert isinstance(provider, ResponsesProvider)
    provider.complete(system="s", prompt="p")

    assert "/openai/responses" in captured["url"]
    assert "api-version=2024-12-01-preview" in captured["url"]


def test_a_chat_completions_url_keeps_the_chat_provider() -> None:
    env = dict(ENV)
    env["AGENTLENS_MODEL_BASE_URL"] = "https://example.openai.azure.com"

    provider = provider_from_env(env=env, transport=httpx.MockTransport(lambda request: httpx.Response(200)))

    assert isinstance(provider, OpenAICompatibleProvider)
    assert not isinstance(provider, ResponsesProvider)


def test_an_empty_responses_output_is_a_provider_error() -> None:
    provider = _provider(lambda request: httpx.Response(200, json={"output": []}))

    with pytest.raises(ProviderError, match="empty completion"):
        provider.complete(system="s", prompt="p")


def test_a_responses_completion_feeds_the_llm_judge() -> None:
    findings = {
        "findings": [
            {
                "metric_id": "RQ-01",
                "score": 3,
                "confidence": 0.8,
                "rationale": "The assistant answers the user's VPN question directly.",
                "evidence": [
                    {"turn": 2, "quote": "Reinstall the GlobalConnect client"}
                ],
            }
        ]
    }
    provider = _provider(
        lambda request: httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(findings)}],
                    }
                ]
            },
        )
    )
    catalogue = load_catalogue()
    judge = LLMJudge(
        family="quality",
        metrics=[catalogue.require("RQ-01")],
        rubrics=load_rubrics(),
        provider=provider,
    )
    conversation = Conversation(
        conversation_id="c-1",
        turns=(
            Turn(index=1, role=Role.USER, text="How do I fix my VPN?"),
            Turn(index=2, role=Role.ASSISTANT, text="Reinstall the GlobalConnect client"),
        ),
    )

    result = judge.evaluate(mask(conversation))

    assert result[0].metric_id == "RQ-01"
    assert result[0].raw == 3
    assert result[0].citations[0].turn == 2


def test_an_http_error_carries_the_body() -> None:
    provider = _provider(
        lambda request: httpx.Response(
            400,
            json={"error": {"message": "text.format is not supported"}},
        )
    )

    with pytest.raises(ProviderError, match="HTTP 400"):
        provider.complete(system="s", prompt="p")
