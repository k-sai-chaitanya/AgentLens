"""Audio transcription providers.

This is the one seam an audio file crosses. It is deliberately separate from the chat model: a
transcription deployment returns segments with time ranges, which the evaluation needs for evidence.
No provider configured means the audio path fails closed with the configuration variables to set.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import httpx

from agentlens.domain.config import ConfigurationError

DEFAULT_API_VERSION = "2024-06-01"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_RETRIES = 0
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_ERROR_BODY_CHARS = 300


class TranscriptionError(RuntimeError):
    """The provider failed, refused the model, or returned no usable segments."""


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """One spoken turn with a time range. `speaker` is present only when the provider diarizes."""

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class Transcript:
    """A provider's complete answer for one audio file."""

    segments: tuple[TranscriptSegment, ...]
    language: str | None
    provider: str
    model: str
    duration_ms: int | None = None


class TranscriptionProvider(Protocol):
    """A provider that turns one audio file into timestamped segments."""

    name: str

    def transcribe(
        self, data: bytes, *, name: str, language: str | None = None
    ) -> Transcript:
        ...  # pragma: no cover - protocol definition


@dataclass(frozen=True, slots=True)
class TranscriptionSettings:
    """Validated audio-provider settings, read once from the environment."""

    kind: str
    base_url: str
    api_key: str
    deployment: str
    api_version: str
    timeout_seconds: float
    max_retries: int
    language: str | None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> TranscriptionSettings | None:
        values = dict(os.environ if env is None else env)
        kind = (values.get("AGENTLENS_TRANSCRIBE_KIND") or "none").strip().lower()
        if kind in {"", "none", "off"}:
            return None
        if kind not in {"azure", "openai"}:
            raise ConfigurationError(
                "AGENTLENS_TRANSCRIBE_KIND must be 'azure', 'openai' or 'none', "
                f"got {kind!r}"
            )
        base_url = (values.get("AGENTLENS_TRANSCRIBE_BASE_URL") or "").strip().rstrip("/")
        api_key = (values.get("AGENTLENS_TRANSCRIBE_API_KEY") or "").strip()
        deployment = (values.get("AGENTLENS_TRANSCRIBE_DEPLOYMENT") or "").strip()
        missing = [
            name
            for name, value in (
                ("AGENTLENS_TRANSCRIBE_BASE_URL", base_url),
                ("AGENTLENS_TRANSCRIBE_API_KEY", api_key),
                ("AGENTLENS_TRANSCRIBE_DEPLOYMENT", deployment),
            )
            if not value
        ]
        if missing:
            raise ConfigurationError(
                "audio transcription is partially configured; set " + ", ".join(missing)
            )
        return cls(
            kind=kind,
            base_url=base_url,
            api_key=api_key,
            deployment=deployment,
            api_version=(values.get("AGENTLENS_TRANSCRIBE_API_VERSION") or "").strip()
            or DEFAULT_API_VERSION,
            timeout_seconds=_read_float(
                values, "AGENTLENS_TRANSCRIBE_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS
            ),
            max_retries=_read_int(
                values, "AGENTLENS_TRANSCRIBE_MAX_RETRIES", DEFAULT_MAX_RETRIES
            ),
            language=(values.get("AGENTLENS_TRANSCRIBE_LANGUAGE") or "").strip() or None,
        )


def _read_float(values: Mapping[str, str], key: str, default: float) -> float:
    raw = (values.get(key) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{key} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ConfigurationError(f"{key} must be positive")
    return value


def _read_int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = (values.get(key) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{key} must be an integer, got {raw!r}") from exc
    if value < 0:
        raise ConfigurationError(f"{key} cannot be negative")
    return value


class AzureTranscriptionProvider:
    """Azure OpenAI or OpenAI `/audio/transcriptions`, with segment timestamps."""

    name = "azure-transcribe"

    def __init__(self, settings: TranscriptionSettings) -> None:
        self._settings = settings

    def _url(self) -> str:
        settings = self._settings
        if settings.kind == "azure":
            return (
                f"{settings.base_url}/openai/deployments/{settings.deployment}"
                f"/audio/transcriptions?api-version={settings.api_version}"
            )
        return f"{settings.base_url}/audio/transcriptions"

    def _headers(self) -> dict[str, str]:
        if self._settings.kind == "azure":
            return {"api-key": self._settings.api_key}
        return {"Authorization": f"Bearer {self._settings.api_key}"}

    def transcribe(
        self, data: bytes, *, name: str, language: str | None = None
    ) -> Transcript:
        settings = self._settings
        form: dict[str, str] = {
            "model": settings.deployment,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "segment",
        }
        if language or settings.language:
            form["language"] = language or settings.language or ""

        last_error: Exception | None = None
        for attempt in range(settings.max_retries + 1):
            try:
                response = httpx.post(
                    self._url(),
                    headers=self._headers(),
                    files={"file": (name, data, "application/octet-stream")},
                    data=form,
                    timeout=settings.timeout_seconds,
                    trust_env=True,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < settings.max_retries:
                    time.sleep(min(2**attempt, 30))
                    continue
                raise TranscriptionError(f"audio provider unavailable: {exc}") from exc

            if response.status_code in RETRYABLE_STATUS and attempt < settings.max_retries:
                last_error = TranscriptionError(_excerpt(response))
                time.sleep(min(2**attempt, 30))
                continue
            if response.status_code >= 400:
                raise TranscriptionError(
                    f"audio provider refused the request ({response.status_code}): "
                    f"{_excerpt(response)}"
                )
            return _parse_transcript(response, provider=self.name, model=settings.deployment)

        raise TranscriptionError(f"audio provider failed: {last_error}")


def _excerpt(response: httpx.Response) -> str:
    return response.text.replace("\n", " ").strip()[:MAX_ERROR_BODY_CHARS]


def _parse_transcript(response: httpx.Response, *, provider: str, model: str) -> Transcript:
    try:
        document = response.json()
    except ValueError as exc:
        raise TranscriptionError("audio provider returned a non-JSON response") from exc
    if not isinstance(document, dict):
        raise TranscriptionError("audio provider returned an unexpected JSON shape")

    language = document.get("language")
    duration_raw = document.get("duration")
    duration_ms = int(float(duration_raw) * 1000) if duration_raw is not None else None
    raw_segments = document.get("segments")
    segments: list[TranscriptSegment] = []
    if isinstance(raw_segments, list):
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            start_ms = int(float(item.get("start") or 0) * 1000)
            end_ms = int(float(item.get("end") or 0) * 1000)
            speaker = item.get("speaker")
            segments.append(
                TranscriptSegment(
                    text=text,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    speaker=str(speaker) if speaker else None,
                )
            )
    if not segments:
        text = str(document.get("text") or "").strip()
        if text:
            segments.append(
                TranscriptSegment(text=text, start_ms=0, end_ms=duration_ms or 0)
            )
    if not segments:
        raise TranscriptionError("audio provider returned no speech segments")
    return Transcript(
        segments=tuple(segments),
        language=str(language) if language else None,
        provider=provider,
        model=model,
        duration_ms=duration_ms,
    )


def provider_from_env(
    env: Mapping[str, str] | None = None,
) -> TranscriptionProvider | None:
    """The configured provider, or None when audio is not configured (fail closed upstream)."""
    settings = TranscriptionSettings.from_env(env)
    if settings is None:
        return None
    return AzureTranscriptionProvider(settings)


__all__ = [
    "AzureTranscriptionProvider",
    "Transcript",
    "TranscriptSegment",
    "TranscriptionError",
    "TranscriptionProvider",
    "TranscriptionSettings",
    "provider_from_env",
]
