"""Audio is a provider seam: configured it maps timestamped segments, unconfigured it refuses."""

from __future__ import annotations

import pytest

from agentlens.domain.config import ConfigurationError
from agentlens.ingest.parse import inspect_document, parse_document
from agentlens.ingest.report import IngestError
from agentlens.ingest.transcribe import (
    Transcript,
    TranscriptionSettings,
    TranscriptSegment,
)

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "


class FakeTranscriber:
    name = "fake-transcriber"

    def __init__(self, transcript: Transcript) -> None:
        self.transcript = transcript

    def transcribe(self, data: bytes, *, name: str, language: str | None = None) -> Transcript:
        return self.transcript


def _transcript(*segments: TranscriptSegment) -> Transcript:
    return Transcript(
        segments=segments,
        language="en",
        provider="fake",
        model="fake-1",
        duration_ms=4000,
    )


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "AGENTLENS_TRANSCRIBE_KIND",
        "AGENTLENS_TRANSCRIBE_BASE_URL",
        "AGENTLENS_TRANSCRIBE_API_KEY",
        "AGENTLENS_TRANSCRIBE_DEPLOYMENT",
        "AGENTLENS_TRANSCRIBE_API_VERSION",
    ):
        monkeypatch.delenv(key, raising=False)


def test_a_diarized_transcript_becomes_timestamped_turns() -> None:
    provider = FakeTranscriber(
        _transcript(
            TranscriptSegment("My VPN drops every few minutes", 0, 1800, speaker="Customer"),
            TranscriptSegment("Reinstall the GlobalConnect client", 1900, 3600, speaker="Agent"),
        )
    )

    result = parse_document(
        name="call.wav", data=WAV, transcription_provider=provider
    )

    assert result.conversation_count == 1
    turns = result.conversations[0].turns
    assert [turn.role.value for turn in turns] == ["user", "assistant"]
    assert turns[0].start_ms == 0
    assert turns[1].end_ms == 3600
    assert result.source_format == "audio"


def test_audio_inspection_suggests_a_segment_profile() -> None:
    provider = FakeTranscriber(
        _transcript(
            TranscriptSegment("Customer: My VPN drops", 0, 1000),
            TranscriptSegment("Agent: Reinstall the client", 1000, 2000),
        )
    )

    inspection = inspect_document(
        name="call.wav", data=WAV, transcription_provider=provider
    )

    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.mode == "segments"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1
    assert inspection.imported.turn_count == 2


def test_an_unlabelled_transcript_is_refused_not_guessed() -> None:
    provider = FakeTranscriber(
        _transcript(
            TranscriptSegment("My VPN drops", 0, 1000),
            TranscriptSegment("Reinstall the client", 1000, 2000),
        )
    )

    with pytest.raises(IngestError, match="no audio segment could be assigned"):
        parse_document(name="call.wav", data=WAV, transcription_provider=provider)


def test_audio_without_a_provider_fails_closed_with_the_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)

    with pytest.raises(IngestError, match="AGENTLENS_TRANSCRIBE_KIND"):
        parse_document(name="call.wav", data=WAV)


def test_partial_transcription_configuration_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="partially configured"):
        TranscriptionSettings.from_env({"AGENTLENS_TRANSCRIBE_KIND": "azure"})


def test_transcription_settings_are_read_from_the_environment() -> None:
    settings = TranscriptionSettings.from_env(
        {
            "AGENTLENS_TRANSCRIBE_KIND": "azure",
            "AGENTLENS_TRANSCRIBE_BASE_URL": "https://example.openai.azure.com",
            "AGENTLENS_TRANSCRIBE_API_KEY": "secret",
            "AGENTLENS_TRANSCRIBE_DEPLOYMENT": "whisper",
        }
    )

    assert settings is not None
    assert settings.kind == "azure"
    assert settings.api_version == "2024-06-01"
    assert settings.language is None
