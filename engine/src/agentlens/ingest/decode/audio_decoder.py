"""Audio decoding through a configured transcription provider.

The provider is deliberately separate from the chat model: it must return segment time ranges, and it
must be configured explicitly. Without one, audio is refused with the variables to set; it is never
parsed as text and never silently dropped.
"""

from __future__ import annotations

import re

from agentlens.ingest.decode.raw import LINE, RawDocument, RawLine
from agentlens.ingest.report import IngestError, Limits
from agentlens.ingest.transcribe import (
    TranscriptionError,
    TranscriptionProvider,
    provider_from_env,
)

_SPEAKER_PREFIX = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _-]{0,40})\s*:\s*(?P<text>.*)$")


def decode_audio(
    data: bytes,
    *,
    name: str,
    limits: Limits,
    provider: TranscriptionProvider | None = None,
) -> RawDocument:
    """Transcribe an audio file into timestamped lines.

    Raises:
        IngestError: when no provider is configured, the provider fails, the file is too large, or
            the result contains no speech.
    """
    if len(data) > limits.max_audio_bytes:
        raise IngestError(
            f"{name} exceeds the {limits.max_audio_bytes // (1024 * 1024)} MB audio limit"
        )
    active = provider or provider_from_env()
    if active is None:
        raise IngestError(
            f"{name} is audio. No transcription provider is configured (the current chat "
            "deployment rejects audioTranscriptions). Set AGENTLENS_TRANSCRIBE_KIND "
            "(azure|openai), AGENTLENS_TRANSCRIBE_BASE_URL, AGENTLENS_TRANSCRIBE_API_KEY and "
            "AGENTLENS_TRANSCRIBE_DEPLOYMENT, or upload a transcript instead."
        )

    try:
        transcript = active.transcribe(data, name=name)
    except TranscriptionError as exc:
        raise IngestError(f"{name}: transcription failed: {exc}") from exc
    if transcript.duration_ms is not None and transcript.duration_ms > limits.max_audio_seconds * 1000:
        raise IngestError(
            f"{name} is {transcript.duration_ms / 1000:.0f}s; the limit is "
            f"{limits.max_audio_seconds}s"
        )

    lines: list[RawLine] = []
    labelled = 0
    for segment in transcript.segments:
        text = segment.text.strip()
        if not text:
            continue
        speaker = segment.speaker
        if speaker is None:
            match = _SPEAKER_PREFIX.match(text)
            if match is not None:
                speaker = match.group(1).strip()
                text = match.group("text").strip()
        if speaker:
            labelled += 1
        if text:
            lines.append(
                RawLine(
                    text=text,
                    kind=LINE,
                    start_ms=segment.start_ms,
                    end_ms=segment.end_ms,
                    speaker=speaker,
                )
            )
    if not lines:
        raise IngestError(f"{name}: the transcription provider returned no usable speech")

    warnings: list[str] = []
    if labelled == 0:
        warnings.append(
            "the transcript has no speaker labels; a diarized provider or a channel map is needed "
            "before roles can be assigned"
        )
    metadata = {
        "transcription_provider": transcript.provider,
        "transcription_model": transcript.model,
        "duration_ms": "" if transcript.duration_ms is None else str(transcript.duration_ms),
    }
    if transcript.language:
        metadata["language"] = transcript.language
    return RawDocument(
        format="audio",
        name=name,
        lines=tuple(lines),
        metadata=metadata,
        warnings=tuple(warnings),
    )


__all__ = ["decode_audio"]
