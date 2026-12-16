"""Azure/OpenAI Responses API provider for the judge panel.

The private gpt-5.6-sol endpoint is exposed as `/openai/responses?api-version=...`, not
`/openai/deployments/<name>/chat/completions`. The two APIs have different request and response
shapes; this subclass keeps the retry, accounting and call-log behaviour of the chat provider and
replaces only the wire format.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx

from agentlens.judges.base import ProviderError
from agentlens.judges.provider_openai import (
    OpenAICompatibleProvider,
    _token_count,
)

RESPONSES_MARKER = "/openai/responses"


class ResponsesProvider(OpenAICompatibleProvider):
    """A provider for the Responses API, selected when the base URL names `/openai/responses`."""

    def _endpoint(self) -> str:
        settings = self._settings
        base = settings.base_url.rstrip("/")
        if RESPONSES_MARKER in base or base.endswith("/responses"):
            return base
        if settings.kind == "azure":
            version = quote(settings.api_version, safe="")
            return f"{base}/openai/responses?api-version={version}"
        return f"{base}/responses"

    def _body(self, system: str, prompt: str) -> dict[str, object]:
        settings = self._settings
        body: dict[str, object] = {
            "model": settings.deployment,
            "instructions": system,
            "input": prompt,
            "max_output_tokens": settings.max_tokens,
        }
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
        if settings.json_mode:
            body["text"] = {"format": {"type": "json_object"}}
        return body

    def _decode(self, response: httpx.Response) -> tuple[str, str, int, int]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("model endpoint returned a non-JSON response") from exc
        if not isinstance(payload, dict):
            raise ProviderError("model endpoint returned a JSON value that is not an object")

        texts: list[str] = []
        output = payload.get("output")
        if isinstance(output, list):
            for item in output:
                if not isinstance(item, dict):
                    continue
                if item.get("type") in {"output_text", "text"} and isinstance(item.get("text"), str):
                    texts.append(item["text"])
                    continue
                if item.get("type") != "message":
                    continue
                content = item.get("content")
                if not isinstance(content, list):
                    continue
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") in {"output_text", "text"} and isinstance(part.get("text"), str):
                        texts.append(part["text"])

        if not texts and isinstance(payload.get("output_text"), str):
            texts.append(payload["output_text"])
        content = "".join(texts).strip()
        if not content:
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
            prompt_tokens = _token_count(
                usage.get("input_tokens", usage.get("prompt_tokens"))
            )
            completion_tokens = _token_count(
                usage.get("output_tokens", usage.get("completion_tokens"))
            )
        return content, model, prompt_tokens, completion_tokens


__all__ = ["RESPONSES_MARKER", "ResponsesProvider"]
