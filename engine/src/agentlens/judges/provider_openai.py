"""OpenAI-compatible model provider for the judge panel.

One implementation covers an OpenAI-compatible gateway and Azure OpenAI: they differ only in the URL
shape and the auth header. The provider records every attempt — prompt hash, model, deployment, token
counts, latency and outcome — and classifies failures so the evaluation can count them instead of
silently scoring nothing.

Environment, read once at construction:

    AGENTLENS_MODEL_KIND                  openai (default) or azure
    AGENTLENS_MODEL_BASE_URL              API root, e.g. https://api.openai.com/v1
    AGENTLENS_MODEL_API_KEY               key; never logged
    AGENTLENS_MODEL_DEPLOYMENT            model name (openai) or deployment name (azure)
    AGENTLENS_MODEL_API_VERSION           azure only, default 2024-10-21
    AGENTLENS_MODEL_TIMEOUT_SECONDS       default 120
    AGENTLENS_MODEL_MAX_RETRIES           default 2
    AGENTLENS_MODEL_MAX_TOKENS            default 4000
    AGENTLENS_MODEL_TOKEN_PARAM           max_completion_tokens (default) or max_tokens
    AGENTLENS_MODEL_TEMPERATURE           omitted by default; set a number only if the model accepts it
    AGENTLENS_MODEL_JSON_MODE             1 (default) or 0
    AGENTLENS_MODEL_TRUST_ENV             1 (default) honours the system proxy; 0 bypasses it
    AGENTLENS_MODEL_CALL_LOG              optional JSONL path, one line per HTTP attempt
    AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK  optional, USD per 1M prompt tokens
    AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK optional, USD per 1M completion tokens

Set both price variables or neither; cost is reported only when a price is configured.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

import httpx

from agentlens.domain.config import ConfigurationError
from agentlens.judges.base import ModelProvider, ProviderError, ProviderUsage

PROVIDER_NAME = "llm"
DEFAULT_API_VERSION = "2024-10-21"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_MAX_TOKENS = 4000
DEFAULT_TOKEN_PARAM = "max_completion_tokens"
DEFAULT_TRUST_ENV = True
MAX_ERROR_BODY_CHARS = 300
MAX_RETRY_SLEEP_SECONDS = 30.0
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

ModelKind = Literal["openai", "azure"]
TokenParam = Literal["max_tokens", "max_completion_tokens"]


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """Validated provider settings. Construct through `from_env`."""

    kind: ModelKind
    base_url: str
    api_key: str
    deployment: str
    api_version: str
    timeout_seconds: float
    max_retries: int
    max_tokens: int
    token_param: TokenParam
    temperature: float | None
    json_mode: bool
    trust_env: bool
    call_log: Path | None
    input_price_per_mtok: float | None
    output_price_per_mtok: float | None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ModelSettings:
        values = dict(os.environ if env is None else env)

        kind_raw = (values.get("AGENTLENS_MODEL_KIND") or "openai").strip().lower()
        if kind_raw not in ("openai", "azure"):
            raise ConfigurationError(
                f"AGENTLENS_MODEL_KIND must be 'openai' or 'azure', got {kind_raw!r}"
            )
        kind: ModelKind = "azure" if kind_raw == "azure" else "openai"

        base_url = (values.get("AGENTLENS_MODEL_BASE_URL") or "").strip().rstrip("/")
        api_key = (values.get("AGENTLENS_MODEL_API_KEY") or "").strip()
        deployment = (values.get("AGENTLENS_MODEL_DEPLOYMENT") or "").strip()
        missing = [
            name
            for name, value in (
                ("AGENTLENS_MODEL_BASE_URL", base_url),
                ("AGENTLENS_MODEL_API_KEY", api_key),
                ("AGENTLENS_MODEL_DEPLOYMENT", deployment),
            )
            if not value
        ]
        if missing:
            raise ConfigurationError(
                "model endpoint is not configured; set "
                + ", ".join(missing)
                + " (or use --judge fake)"
            )

        api_version = (
            (values.get("AGENTLENS_MODEL_API_VERSION") or "").strip() or DEFAULT_API_VERSION
        )
        timeout_seconds = _read_float(
            values, "AGENTLENS_MODEL_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS, minimum=1.0
        )
        max_retries = _read_int(values, "AGENTLENS_MODEL_MAX_RETRIES", DEFAULT_MAX_RETRIES, minimum=0)
        max_tokens = _read_int(values, "AGENTLENS_MODEL_MAX_TOKENS", DEFAULT_MAX_TOKENS, minimum=1)
        token_param_raw = (values.get("AGENTLENS_MODEL_TOKEN_PARAM") or "").strip().lower()
        token_param: TokenParam = (
            "max_tokens" if token_param_raw == "max_tokens" else "max_completion_tokens"
        )
        if token_param_raw not in ("", "max_tokens", "max_completion_tokens"):
            raise ConfigurationError(
                "AGENTLENS_MODEL_TOKEN_PARAM must be max_tokens or max_completion_tokens, "
                f"got {token_param_raw!r}"
            )
        temperature = _read_optional_float(values, "AGENTLENS_MODEL_TEMPERATURE")
        json_mode = _read_bool(values, "AGENTLENS_MODEL_JSON_MODE", default=True)
        trust_env = _read_bool(values, "AGENTLENS_MODEL_TRUST_ENV", default=DEFAULT_TRUST_ENV)
        call_log = _read_call_log(values)
        input_price = _read_optional_float(values, "AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK")
        output_price = _read_optional_float(values, "AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK")
        if (input_price is None) != (output_price is None):
            raise ConfigurationError(
                "set both AGENTLENS_MODEL_PRICE_INPUT_PER_MTOK and "
                "AGENTLENS_MODEL_PRICE_OUTPUT_PER_MTOK, or neither"
            )

        return cls(
            kind=kind,
            base_url=base_url,
            api_key=api_key,
            deployment=deployment,
            api_version=api_version,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            max_tokens=max_tokens,
            token_param=token_param,
            temperature=temperature,
            json_mode=json_mode,
            trust_env=trust_env,
            call_log=call_log,
            input_price_per_mtok=input_price,
            output_price_per_mtok=output_price,
        )


class OpenAICompatibleProvider:
    """A chat-completions provider with a recorded, retried, fail-closed call path.

    One provider is shared by every worker of a concurrent evaluation, so the usage counters and
    the call log are guarded by a lock: `usage()` is read after the run and must see every call.
    """

    name = PROVIDER_NAME

    def __init__(
        self,
        settings: ModelSettings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._model = settings.deployment
        self._lock = threading.Lock()
        self._calls = 0
        self._attempts = 0
        self._failures = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._latency_ms = 0

    def usage(self) -> ProviderUsage:
        with self._lock:
            model = self._model
            calls = self._calls
            attempts = self._attempts
            failures = self._failures
            prompt_tokens = self._prompt_tokens
            completion_tokens = self._completion_tokens
            latency_ms = self._latency_ms

        cost: float | None = None
        if (
            self._settings.input_price_per_mtok is not None
            and self._settings.output_price_per_mtok is not None
        ):
            cost = (
                prompt_tokens / 1_000_000 * self._settings.input_price_per_mtok
                + completion_tokens / 1_000_000 * self._settings.output_price_per_mtok
            )
        return ProviderUsage(
            provider=self._settings.kind,
            model=model,
            deployment=self._settings.deployment,
            calls=calls,
            attempts=attempts,
            failures=failures,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=cost,
        )

    def complete(self, *, system: str, prompt: str) -> str:
        settings = self._settings
        prompt_hash = _prompt_hash(system, prompt)
        with self._lock:
            self._calls += 1
        last_error = "model request failed"

        for attempt in range(1, settings.max_retries + 2):
            with self._lock:
                self._attempts += 1
            started = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=settings.timeout_seconds,
                    transport=self._transport,
                    trust_env=settings.trust_env,
                ) as client:
                    response = client.post(
                        self._endpoint(),
                        headers=self._headers(),
                        json=self._body(system, prompt),
                    )
            except httpx.HTTPError as exc:
                latency = _elapsed_ms(started)
                with self._lock:
                    self._latency_ms += latency
                last_error = _transport_message(exc, settings.timeout_seconds)
                self._record(
                    prompt_hash=prompt_hash,
                    attempt=attempt,
                    status=0,
                    outcome="transport_error",
                    latency_ms=latency,
                    error=last_error,
                )
                if attempt <= settings.max_retries:
                    time.sleep(_delay(attempt))
                    continue
                with self._lock:
                    self._failures += 1
                raise ProviderError(last_error) from exc

            latency = _elapsed_ms(started)
            with self._lock:
                self._latency_ms += latency
            status = response.status_code

            if status in RETRYABLE_STATUS and attempt <= settings.max_retries:
                self._record(
                    prompt_hash=prompt_hash,
                    attempt=attempt,
                    status=status,
                    outcome="retry",
                    latency_ms=latency,
                    error=f"HTTP {status}",
                )
                time.sleep(_delay(attempt, response))
                continue

            if status >= 400:
                with self._lock:
                    self._failures += 1
                message = self._status_message(status, response)
                self._record(
                    prompt_hash=prompt_hash,
                    attempt=attempt,
                    status=status,
                    outcome="http_error",
                    latency_ms=latency,
                    error=message,
                )
                raise ProviderError(message)

            try:
                content, model, prompt_tokens, completion_tokens = self._decode(response)
            except ProviderError as exc:
                with self._lock:
                    self._failures += 1
                self._record(
                    prompt_hash=prompt_hash,
                    attempt=attempt,
                    status=status,
                    outcome="invalid_response",
                    latency_ms=latency,
                    error=str(exc),
                )
                raise

            with self._lock:
                self._model = model
                self._prompt_tokens += prompt_tokens
                self._completion_tokens += completion_tokens
            self._record(
                prompt_hash=prompt_hash,
                attempt=attempt,
                status=status,
                outcome="ok",
                latency_ms=latency,
                error=None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
            return content

        with self._lock:
            self._failures += 1
        raise ProviderError(last_error)

    def _endpoint(self) -> str:
        settings = self._settings
        if settings.kind == "azure":
            deployment = quote(settings.deployment, safe="")
            version = quote(settings.api_version, safe="")
            return (
                f"{settings.base_url}/openai/deployments/{deployment}"
                f"/chat/completions?api-version={version}"
            )
        return f"{settings.base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._settings.kind == "azure":
            headers["api-key"] = self._settings.api_key
        else:
            headers["Authorization"] = f"Bearer {self._settings.api_key}"
        return headers

    def _body(self, system: str, prompt: str) -> dict[str, object]:
        settings = self._settings
        body: dict[str, object] = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            settings.token_param: settings.max_tokens,
        }
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
        if settings.kind == "openai":
            body["model"] = settings.deployment
        if settings.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    def _decode(self, response: httpx.Response) -> tuple[str, str, int, int]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("model endpoint returned a non-JSON response") from exc
        if not isinstance(payload, dict):
            raise ProviderError("model endpoint returned a JSON value that is not an object")

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError("model response has no choices")
        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderError("model response choice is not an object")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ProviderError("model response choice has no message")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("model returned an empty completion")

        raw_model = payload.get("model")
        model = (
            raw_model
            if isinstance(raw_model, str) and raw_model.strip()
            else self._settings.deployment
        )

        prompt_tokens = 0
        completion_tokens = 0
        usage = payload.get("usage")
        if isinstance(usage, dict):
            prompt_tokens = _token_count(usage.get("prompt_tokens", usage.get("input_tokens")))
            completion_tokens = _token_count(
                usage.get("completion_tokens", usage.get("output_tokens"))
            )
        return content.strip(), model, prompt_tokens, completion_tokens

    def _status_message(self, status: int, response: httpx.Response) -> str:
        hints = {
            400: "check the request settings",
            401: "check AGENTLENS_MODEL_API_KEY",
            403: "the key is not allowed to use this deployment, or the endpoint is network-restricted",
            404: "check AGENTLENS_MODEL_BASE_URL and AGENTLENS_MODEL_DEPLOYMENT",
            429: "rate limited by the endpoint",
        }
        hint = hints.get(status, "the endpoint is unavailable" if status >= 500 else "")
        body = " ".join(response.text.split())[:MAX_ERROR_BODY_CHARS]
        if status == 400:
            lowered = body.lower()
            if "max_completion_tokens" in lowered or "max_tokens" in lowered:
                hint = (
                    "this model needs a different token parameter; set "
                    "AGENTLENS_MODEL_TOKEN_PARAM=max_tokens or max_completion_tokens"
                )
            elif "temperature" in lowered:
                hint = (
                    "this model rejects that temperature; set "
                    "AGENTLENS_MODEL_TEMPERATURE to a supported value or leave it unset"
                )
            elif self._settings.json_mode:
                hint = f"{hint}; if the endpoint rejects response_format, set AGENTLENS_MODEL_JSON_MODE=0"
        message = f"model endpoint returned HTTP {status}"
        if hint:
            message += f" ({hint})"
        if body:
            message += f": {body}"
        return message

    def _record(
        self,
        *,
        prompt_hash: str,
        attempt: int,
        status: int,
        outcome: str,
        latency_ms: int,
        error: str | None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> None:
        if self._settings.call_log is None:
            return
        with self._lock:
            record = {
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "provider": self._settings.kind,
                "model": self._model,
                "deployment": self._settings.deployment,
                "prompt_hash": prompt_hash,
                "attempt": attempt,
                "status": status,
                "outcome": outcome,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "latency_ms": latency_ms,
                "error": error,
            }
            try:
                with self._settings.call_log.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, sort_keys=True) + "\n")
            except OSError as exc:
                raise ProviderError(f"cannot write the model call log: {exc}") from exc


def provider_from_env(
    *,
    env: Mapping[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
    json_mode: bool | None = None,
) -> ModelProvider:
    """Build the configured provider. Raises `ConfigurationError` before any model call.

    A base URL naming the Responses API selects `ResponsesProvider`; every other URL keeps the
    chat-completions provider. This is what lets the private gpt-5.6-sol endpoint work without a
    code change when the client only has its `/openai/responses` URL.

    `json_mode` overrides `AGENTLENS_MODEL_JSON_MODE` for one caller. The judge needs JSON output;
    the Ask AgentLens companion answers in plain text and turns it off, because endpoints reject
    `response_format: json_object` when the prompt does not mention JSON.
    """
    settings = ModelSettings.from_env(env)
    if json_mode is not None:
        settings = replace(settings, json_mode=json_mode)
    values = dict(os.environ if env is None else env)
    api = (values.get("AGENTLENS_MODEL_API") or "chat").strip().lower()
    if api not in {"chat", "responses"}:
        raise ConfigurationError(
            f"AGENTLENS_MODEL_API must be 'chat' or 'responses', got {api!r}"
        )
    if api == "responses" or "/openai/responses" in settings.base_url or settings.base_url.rstrip(
        "/"
    ).endswith("/responses"):
        from agentlens.judges.provider_responses import ResponsesProvider

        return ResponsesProvider(settings, transport=transport)
    return OpenAICompatibleProvider(settings, transport=transport)


def _prompt_hash(system: str, prompt: str) -> str:
    return hashlib.sha256((system + "\x00" + prompt).encode("utf-8")).hexdigest()


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _delay(attempt: int, response: httpx.Response | None = None) -> float:
    if response is not None:
        raw = (response.headers.get("retry-after") or "").strip()
        if raw.isdigit():
            return min(float(raw), MAX_RETRY_SLEEP_SECONDS)
    return min(2.0 ** (attempt - 1), 8.0)


def _transport_message(exc: httpx.HTTPError, timeout_seconds: float) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return f"model request timed out after {timeout_seconds:g}s"
    if isinstance(exc, httpx.ConnectError):
        # The cause names the real problem: a proxy that cannot resolve the host, DNS, a firewall.
        # Without it the operator only sees "could not connect" and has to guess.
        cause = exc.__cause__
        detail = f": {type(cause).__name__}: {cause}" if cause is not None else f": {exc}"
        return f"could not connect to AGENTLENS_MODEL_BASE_URL{detail}"
    return f"model transport error: {exc.__class__.__name__}: {exc}"


def _token_count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _read_int(
    env: Mapping[str, str], name: str, default: int, *, minimum: int
) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ConfigurationError(f"{name} must be at least {minimum}, got {value}")
    return value


def _read_float(
    env: Mapping[str, str], name: str, default: float, *, minimum: float
) -> float:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}") from exc
    if value < minimum:
        raise ConfigurationError(f"{name} must be at least {minimum}, got {value}")
    return value


def _read_optional_float(env: Mapping[str, str], name: str) -> float | None:
    raw = (env.get(name) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}") from exc
    if value < 0:
        raise ConfigurationError(f"{name} must be zero or positive, got {value}")
    return value


def _read_bool(env: Mapping[str, str], name: str, *, default: bool) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigurationError(f"{name} must be 1/0, true/false, yes/no or on/off, got {raw!r}")


def _read_call_log(env: Mapping[str, str]) -> Path | None:
    raw = (env.get("AGENTLENS_MODEL_CALL_LOG") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8"):
            pass
    except OSError as exc:
        raise ConfigurationError(f"AGENTLENS_MODEL_CALL_LOG is not writable: {exc}") from exc
    return path


__all__ = [
    "DEFAULT_API_VERSION",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_TIMEOUT_SECONDS",
    "DEFAULT_TOKEN_PARAM",
    "DEFAULT_TRUST_ENV",
    "PROVIDER_NAME",
    "RETRYABLE_STATUS",
    "ModelKind",
    "ModelSettings",
    "OpenAICompatibleProvider",
    "TokenParam",
    "provider_from_env",
]
