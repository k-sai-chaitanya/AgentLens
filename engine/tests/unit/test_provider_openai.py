"""The OpenAI-compatible provider: URL shape, auth, retries, usage and recorded failures."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from agentlens.domain.config import ConfigurationError
from agentlens.judges.base import ProviderError
from agentlens.judges.provider_openai import (
    ModelSettings,
    OpenAICompatibleProvider,
    provider_from_env,
)

BASE_ENV = {
    "AGENTLENS_MODEL_BASE_URL": "https://models.example/v1",
    "AGENTLENS_MODEL_API_KEY": "secret-key",
    "AGENTLENS_MODEL_DEPLOYMENT": "judge-1",
}

Handler = Callable[[httpx.Request], httpx.Response]


def _settings(**overrides: str) -> ModelSettings:
    return ModelSettings.from_env({**BASE_ENV, **overrides})


def _completion(
    content: str = '{"findings":[]}',
    *,
    model: str = "judge-1",
    prompt_tokens: int = 120,
    completion_tokens: int = 40,
) -> dict[str, object]:
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }


def _provider(handler: Handler, **overrides: str) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(_settings(**overrides), transport=httpx.MockTransport(handler))


def test_settings_defaults_are_explicit() -> None:
    settings = _settings()

    assert settings.kind == "openai"
    assert settings.api_version == "2024-10-21"
    assert settings.timeout_seconds == 120.0
    assert settings.max_retries == 2
    assert settings.max_tokens == 4000
    assert settings.token_param == "max_completion_tokens"
    assert settings.temperature is None
    assert settings.json_mode is True
    assert settings.trust_env is True
    assert settings.call_log is None
    assert settings.input_price_per_mtok is None


def test_trust_env_can_be_disabled() -> None:
    assert _settings().trust_env is True
    assert _settings(AGENTLENS_MODEL_TRUST_ENV="0").trust_env is False


def test_blank_api_version_falls_back_to_the_default() -> None:
    assert _settings(AGENTLENS_MODEL_API_VERSION="   ").api_version == "2024-10-21"


@pytest.mark.parametrize(
    "name",
    ["AGENTLENS_MODEL_BASE_URL", "AGENTLENS_MODEL_API_KEY", "AGENTLENS_MODEL_DEPLOYMENT"],
)
def test_missing_settings_name_the_variable(name: str) -> None:
    env = {key: value for key, value in BASE_ENV.items() if key != name}

    with pytest.raises(ConfigurationError, match=name):
        ModelSettings.from_env(env)


def test_unknown_kind_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="AGENTLENS_MODEL_KIND"):
        _settings(AGENTLENS_MODEL_KIND="bedrock")


def test_only_one_price_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="PRICE_OUTPUT_PER_MTOK"):
        _settings(AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK="0.15")


def test_bad_boolean_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="AGENTLENS_MODEL_JSON_MODE"):
        _settings(AGENTLENS_MODEL_JSON_MODE="maybe")


def test_openai_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    provider = _provider(handler)
    text = provider.complete(system="be strict", prompt="judge this")

    assert text == '{"findings":[]}'
    request = seen[0]
    assert str(request.url) == "https://models.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer secret-key"
    body = json.loads(request.content)
    assert body["model"] == "judge-1"
    assert body["messages"][0] == {"role": "system", "content": "be strict"}
    assert body["messages"][1] == {"role": "user", "content": "judge this"}
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_completion_tokens"] == 4000
    assert "temperature" not in body


def test_azure_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    provider = _provider(
        handler,
        AGENTLENS_MODEL_KIND="azure",
        AGENTLENS_MODEL_BASE_URL="https://resource.openai.azure.com",
        AGENTLENS_MODEL_API_VERSION="2024-06-01",
    )
    provider.complete(system="s", prompt="p")

    request = seen[0]
    assert str(request.url) == (
        "https://resource.openai.azure.com/openai/deployments/judge-1/chat/completions"
        "?api-version=2024-06-01"
    )
    assert request.headers["api-key"] == "secret-key"
    assert "authorization" not in request.headers
    body = json.loads(request.content)
    assert "model" not in body


def test_json_mode_can_be_disabled() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    _provider(handler, AGENTLENS_MODEL_JSON_MODE="0").complete(system="s", prompt="p")

    assert "response_format" not in json.loads(seen[0].content)


def test_provider_from_env_can_override_json_mode_for_plain_text() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion(content="plain text answer"))

    provider = provider_from_env(
        env=BASE_ENV,
        transport=httpx.MockTransport(handler),
        json_mode=False,
    )

    assert provider.complete(system="s", prompt="p") == "plain text answer"
    assert "response_format" not in json.loads(seen[0].content)


def test_legacy_token_parameter_can_be_selected() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    _provider(handler, AGENTLENS_MODEL_TOKEN_PARAM="max_tokens").complete(system="s", prompt="p")

    body = json.loads(seen[0].content)
    assert body["max_tokens"] == 4000
    assert "max_completion_tokens" not in body


def test_temperature_is_only_sent_when_configured() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    _provider(handler, AGENTLENS_MODEL_TEMPERATURE="1").complete(system="s", prompt="p")

    assert json.loads(seen[0].content)["temperature"] == 1.0


def test_unknown_token_parameter_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="AGENTLENS_MODEL_TOKEN_PARAM"):
        _settings(AGENTLENS_MODEL_TOKEN_PARAM="max_output_tokens")


def test_token_parameter_error_hints_at_the_setting() -> None:
    provider = _provider(
        lambda request: httpx.Response(
            400,
            json={"error": {"message": "Unsupported parameter: 'max_tokens' is not supported"}},
        )
    )

    with pytest.raises(ProviderError, match="AGENTLENS_MODEL_TOKEN_PARAM"):
        provider.complete(system="s", prompt="p")


def test_usage_records_model_tokens_and_latency() -> None:
    provider = _provider(
        lambda request: httpx.Response(200, json=_completion(model="judge-2026")),
    )

    provider.complete(system="s", prompt="p")

    usage = provider.usage()
    assert (usage.provider, usage.model, usage.deployment) == ("openai", "judge-2026", "judge-1")
    assert (usage.calls, usage.attempts, usage.retries, usage.failures) == (1, 1, 0, 0)
    assert (usage.prompt_tokens, usage.completion_tokens) == (120, 40)
    assert usage.latency_ms >= 0
    assert usage.estimated_cost_usd is None


def test_retry_after_rate_limit_then_success() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "slow down"})
        return httpx.Response(200, json=_completion())

    provider = _provider(handler)
    provider.complete(system="s", prompt="p")

    usage = provider.usage()
    assert calls == 2
    assert (usage.calls, usage.attempts, usage.retries, usage.failures) == (1, 2, 1, 0)
    assert usage.prompt_tokens == 120


def test_client_error_is_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": "bad request"})

    provider = _provider(handler)

    with pytest.raises(ProviderError) as caught:
        provider.complete(system="s", prompt="p")

    assert calls == 1
    assert "HTTP 400" in str(caught.value)
    assert "AGENTLENS_MODEL_JSON_MODE=0" in str(caught.value)
    assert provider.usage().failures == 1


def test_transport_error_is_retried_then_reported() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("network down")
        return httpx.Response(200, json=_completion())

    provider = _provider(handler)
    provider.complete(system="s", prompt="p")

    usage = provider.usage()
    assert calls == 2
    assert (usage.attempts, usage.retries, usage.failures) == (2, 1, 0)


def test_exhausted_retries_raise_provider_error() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": "unavailable"})

    provider = _provider(handler, AGENTLENS_MODEL_MAX_RETRIES="1")

    with pytest.raises(ProviderError, match="HTTP 503"):
        provider.complete(system="s", prompt="p")

    assert calls == 2
    assert provider.usage().failures == 1


def test_empty_completion_is_refused() -> None:
    provider = _provider(
        lambda request: httpx.Response(200, json=_completion(content="   ")),
    )

    with pytest.raises(ProviderError, match="empty completion"):
        provider.complete(system="s", prompt="p")

    assert provider.usage().failures == 1


def test_malformed_payload_is_refused() -> None:
    provider = _provider(lambda request: httpx.Response(200, text="not json"))

    with pytest.raises(ProviderError, match="non-JSON"):
        provider.complete(system="s", prompt="p")


def test_missing_choices_are_refused() -> None:
    provider = _provider(lambda request: httpx.Response(200, json={"choices": []}))

    with pytest.raises(ProviderError, match="no choices"):
        provider.complete(system="s", prompt="p")


def test_call_log_records_prompt_hash_and_tokens(tmp_path: Path) -> None:
    log = tmp_path / "calls" / "judge.jsonl"
    provider = _provider(
        lambda request: httpx.Response(200, json=_completion()),
        AGENTLENS_MODEL_CALL_LOG=str(log),
    )

    provider.complete(system="s", prompt="p")

    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    record = records[0]
    assert len(record["prompt_hash"]) == 64
    assert record["outcome"] == "ok"
    assert record["status"] == 200
    assert (record["prompt_tokens"], record["completion_tokens"]) == (120, 40)
    assert record["model"] == "judge-1"
    assert "secret-key" not in json.dumps(record)


def test_cost_is_computed_only_when_prices_are_configured() -> None:
    provider = _provider(
        lambda request: httpx.Response(200, json=_completion()),
        AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK="2.0",
        AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK="8.0",
    )

    provider.complete(system="s", prompt="p")

    usage = provider.usage()
    assert usage.estimated_cost_usd == pytest.approx(120 / 1_000_000 * 2.0 + 40 / 1_000_000 * 8.0)


def test_provider_from_env_builds_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in BASE_ENV.items():
        monkeypatch.setenv(name, value)

    provider = provider_from_env(transport=httpx.MockTransport(lambda request: httpx.Response(200)))

    assert provider.name == "llm"
    assert provider.usage().deployment == "judge-1"


def test_concurrent_calls_are_all_counted_and_all_logged(tmp_path: Path) -> None:
    """A shared provider is used by every worker of a concurrent run; no call may go missing."""

    import threading

    log = tmp_path / "calls" / "judge.jsonl"
    provider = _provider(
        lambda request: httpx.Response(200, json=_completion()),
        AGENTLENS_MODEL_CALL_LOG=str(log),
    )
    calls_per_thread = 5
    errors: list[BaseException] = []

    def work() -> None:
        try:
            for _ in range(calls_per_thread):
                provider.complete(system="s", prompt="p")
        except BaseException as exc:  # a thread cannot fail the test by itself
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors, errors
    expected = len(threads) * calls_per_thread
    usage = provider.usage()
    assert usage.calls == expected
    assert usage.attempts == expected
    assert usage.failures == 0
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(records) == expected
    assert all(record["prompt_hash"] and record["outcome"] == "ok" for record in records)
