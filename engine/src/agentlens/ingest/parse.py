"""One entry point for every input file.

`parse_document` keeps the existing adapters as the default for the five formats they already read,
so current behaviour cannot drift. `profile=` selects the declarative mapping path; `profile="auto"`
runs the deterministic suggestion first. `inspect_document` is the preview the console and CLI show
before anything is evaluated.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentlens.domain.conversation import Conversation
from agentlens.ingest.csv_ import parse_csv
from agentlens.ingest.decode import Decoded, Detected, RawDocument, decode_document
from agentlens.ingest.json_ import parse_json, parse_jsonl
from agentlens.ingest.mapping.engine import apply_profile
from agentlens.ingest.mapping.profile import SourceProfile, load_profile
from agentlens.ingest.mapping.suggest import (
    ProfileSuggestion,
    guess_profile,
    suggest_with_model,
)
from agentlens.ingest.report import ImportResult, IngestError, Limits
from agentlens.ingest.text import parse_text
from agentlens.ingest.transcribe import TranscriptionProvider
from agentlens.ingest.xlsx_ import parse_xlsx

_LEGACY = {
    ".txt": "text",
    ".csv": "csv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".xlsx": "xlsx",
}
_AUTO = "auto"


@dataclass(frozen=True, slots=True)
class Inspection:
    """What a caller needs to show before an evaluation: detection, extraction and a preview."""

    detected: Detected
    document: RawDocument
    suggestion: ProfileSuggestion | None
    imported: ImportResult | None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        preview = [] if self.imported is None else [
            _preview(conversation) for conversation in self.imported.conversations[:5]
        ]
        return {
            "detected": {
                "format": self.detected.format,
                "confidence": self.detected.confidence,
                "reason": self.detected.reason,
                "binary": self.detected.binary,
            },
            "document": self.document.to_summary(),
            "suggestion": None
            if self.suggestion is None
            else {
                "source": self.suggestion.source,
                "confidence": self.suggestion.confidence,
                "evidence": list(self.suggestion.evidence),
                "profile": self.suggestion.profile.to_dict(),
            },
            "preview": preview,
            "imported": None
            if self.imported is None
            else {
                "conversations": self.imported.conversation_count,
                "turns": self.imported.turn_count,
                "rejected": len(self.imported.rejected),
                "profile_id": self.imported.profile_id,
                "mapping_version": self.imported.mapping_version,
            },
            "warnings": list(self.warnings),
        }


def _preview(conversation: Conversation) -> dict[str, Any]:
    return {
        "conversation_id": conversation.conversation_id,
        "turns": [
            {
                "index": turn.index,
                "role": turn.role.value,
                "text": turn.text[:300],
                "timestamp": turn.timestamp,
            }
            for turn in conversation.turns[:8]
        ],
        "agent_id": conversation.agent_id,
        "agent_version": conversation.agent_version,
        "intent": conversation.intent,
        "metadata": dict(conversation.metadata),
    }


def _decode(
    name: str,
    text: str | None,
    data: bytes | None,
    limits: Limits,
    transcription_provider: TranscriptionProvider | None = None,
) -> Decoded:
    payload = data if data is not None else (text or "").encode("utf-8")
    return decode_document(
        payload,
        name=name,
        text=text,
        limits=limits,
        transcription_provider=transcription_provider,
    )


def _auto_profile(document: RawDocument) -> SourceProfile:
    return guess_profile(document).profile


def parse_with_profile(
    *,
    name: str,
    profile: SourceProfile | str | Path,
    text: str | None = None,
    data: bytes | None = None,
    limits: Limits | None = None,
    transcription_provider: TranscriptionProvider | None = None,
) -> ImportResult:
    """Decode a file and apply one profile. This is the deterministic smart path."""
    limits = limits or Limits()
    decoded = _decode(name, text, data, limits, transcription_provider)
    if isinstance(profile, str) and profile == _AUTO:
        active = _auto_profile(decoded.document)
    elif isinstance(profile, SourceProfile):
        active = profile
    else:
        active = load_profile(profile)
    return apply_profile(decoded.document, active, limits=limits)


def _legacy_parse(
    kind: str,
    *,
    name: str,
    text: str | None,
    data: bytes | None,
    limits: Limits,
) -> ImportResult:
    if kind == "text":
        return parse_text(text or "", source_ref=name, limits=limits)
    if kind == "csv":
        return parse_csv(text or "", source_ref=name, limits=limits)
    if kind == "json":
        return parse_json(text or "", source_ref=name, limits=limits)
    if kind == "jsonl":
        return parse_jsonl(text or "", source_ref=name, limits=limits)
    return parse_xlsx(data if data is not None else Path(name), source_ref=name, limits=limits)


def _auto_map(
    *,
    name: str,
    text: str | None,
    data: bytes | None,
    limits: Limits,
    transcription_provider: TranscriptionProvider | None,
) -> ImportResult:
    decoded = _decode(name, text, data, limits, transcription_provider)
    if decoded.detected.format not in {
        "pdf",
        "docx",
        "xlsx",
        "csv",
        "json",
        "jsonl",
        "text",
        "audio",
    }:
        raise IngestError(
            f"{name} was detected as {decoded.detected.format}; supply a source profile or convert "
            "it to TXT, CSV, JSON, JSONL, XLSX, PDF or DOCX"
        )
    return apply_profile(decoded.document, _auto_profile(decoded.document), limits=limits)


def parse_document(
    *,
    name: str,
    text: str | None = None,
    data: bytes | None = None,
    profile: SourceProfile | str | Path | None = None,
    limits: Limits | None = None,
    transcription_provider: TranscriptionProvider | None = None,
    auto: bool = False,
) -> ImportResult:
    """Parse a file with the legacy adapter, the mapping path, or both.

    `profile=None` keeps the existing adapter for the five original formats and maps PDF/DOCX with
    the deterministic suggestion. `profile="auto"` forces the mapping path. `auto=True` tries the
    legacy adapter first and falls back to the mapping path when it raises or returns a blocked /
    empty result; this is what the console uses.
    """
    limits = limits or Limits()
    suffix = Path(name).suffix.lower()

    if profile is not None:
        return parse_with_profile(
            name=name,
            profile=profile,
            text=text,
            data=data,
            limits=limits,
            transcription_provider=transcription_provider,
        )

    if suffix in _LEGACY:
        kind = _LEGACY[suffix]
        try:
            result = _legacy_parse(
                kind, name=name, text=text, data=data, limits=limits
            )
        except IngestError as legacy_error:
            if not auto:
                raise
            try:
                return _auto_map(
                    name=name,
                    text=text,
                    data=data,
                    limits=limits,
                    transcription_provider=transcription_provider,
                )
            except IngestError as auto_error:
                raise IngestError(
                    f"{legacy_error}; automatic mapping also failed: {auto_error}"
                ) from None

        if auto and (result.blocked or not result.conversations):
            try:
                recovered = _auto_map(
                    name=name,
                    text=text,
                    data=data,
                    limits=limits,
                    transcription_provider=transcription_provider,
                )
            except IngestError:
                return result
            if recovered.conversations and not recovered.blocked:
                return recovered
        return result

    return _auto_map(
        name=name,
        text=text,
        data=data,
        limits=limits,
        transcription_provider=transcription_provider,
    )


def inspect_document(
    *,
    name: str,
    text: str | None = None,
    data: bytes | None = None,
    provider: Any | None = None,
    use_model: bool = False,
    limits: Limits | None = None,
    transcription_provider: TranscriptionProvider | None = None,
    auto: bool = True,
) -> Inspection:
    """Decode, suggest a profile and preview what the run will actually use.

    With `auto=True` (the console's preview) the legacy adapter is tried first, exactly as the upload
    will, and the mapping suggestion is only used when the legacy path cannot produce conversations.
    """
    limits = limits or Limits()
    decoded = _decode(name, text, data, limits, transcription_provider)
    warnings = list(decoded.document.warnings)
    suggestion: ProfileSuggestion | None = None
    imported: ImportResult | None = None

    if use_model and provider is not None:
        suggestion = suggest_with_model(decoded.document, provider)
    elif auto:
        try:
            candidate = parse_document(
                name=name,
                text=text,
                data=data,
                limits=limits,
                transcription_provider=transcription_provider,
                auto=True,
            )
        except IngestError as exc:
            warnings.append(str(exc))
            candidate = None
        if candidate is not None and candidate.conversations:
            imported = candidate
            if candidate.profile_id is None:
                warnings.append(
                    f"parsed with the built-in {decoded.detected.format} adapter"
                )
            else:
                try:
                    suggestion = guess_profile(decoded.document)
                except IngestError:
                    suggestion = None

    if imported is None:
        if suggestion is None:
            try:
                suggestion = guess_profile(decoded.document)
            except IngestError as exc:
                warnings.append(str(exc))
        if suggestion is not None:
            try:
                imported = apply_profile(decoded.document, suggestion.profile, limits=limits)
            except (IngestError, ValueError) as exc:
                warnings.append(f"the suggested profile did not map: {exc}")

    return Inspection(
        detected=decoded.detected,
        document=decoded.document,
        suggestion=suggestion,
        imported=imported,
        warnings=tuple(warnings),
    )


__all__ = [
    "Inspection",
    "inspect_document",
    "parse_document",
    "parse_with_profile",
]
