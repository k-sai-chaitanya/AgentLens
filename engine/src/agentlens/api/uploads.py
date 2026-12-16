"""Uploaded sources, shared by the console (`/api`) and the ledger API (`/v1`).

A parsed upload lives for the life of the process so the console's Validate and Start, or a queued
`/v1` run, reuse one parse instead of reading the same bytes twice. It is not part of the ledger:
what a run produced is stored, the file that produced it is not.

The suffix allow-list lives here, next to the parser that enforces it, so `/api` and `/v1` cannot
drift apart on what they accept.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentlens.domain.conversation import Conversation, Role
from agentlens.ingest import ImportResult, IngestError
from agentlens.ingest.parse import parse_document as parse_input

UPLOAD_SUFFIXES = {
    ".txt",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".xlsx",
    ".pdf",
    ".docx",
    ".mp3",
    ".wav",
    ".m4a",
    ".mp4",
}

#: Binary sources arrive as base64 because the console posts JSON, not multipart.
BINARY_SUFFIXES = {".xlsx", ".pdf", ".docx", ".mp3", ".wav", ".m4a", ".mp4"}


@dataclass(frozen=True, slots=True)
class UploadedSource:
    """A parsed upload held for the life of the process, so Validate and Start reuse one parse."""

    id: str
    name: str
    suffix: str
    size: int
    conversations: tuple[Conversation, ...]
    excluded: int
    blocked: bool
    created_at: str
    profile_id: str | None = None
    mapping_version: int | None = None
    warnings: tuple[str, ...] = ()

    def summary(self) -> dict[str, Any]:
        turns = sum(len(conversation.turns) for conversation in self.conversations)
        return {
            "id": self.id,
            "name": self.name,
            "format": self.suffix.lstrip("."),
            "size": self.size,
            "conversations": len(self.conversations),
            "turns": turns,
            "excluded": self.excluded,
            "invalid_pct": round(
                self.excluded / (len(self.conversations) + self.excluded) * 100, 1
            )
            if self.conversations or self.excluded
            else 0.0,
            "blocked": self.blocked,
            "tool_traces": sum(
                1
                for conversation in self.conversations
                if any(turn.role is Role.TOOL for turn in conversation.turns)
            ),
            "created_at": self.created_at,
            "profile_id": self.profile_id,
            "mapping_version": self.mapping_version,
            "warnings": list(self.warnings),
        }


_STORE: dict[str, UploadedSource] = {}
_LOCK = threading.Lock()


def parse_upload(
    name: str,
    text: str,
    data: bytes | None = None,
    profile: str | None = None,
    auto: bool = False,
) -> ImportResult:
    suffix = Path(name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        raise IngestError(
            f"{suffix or 'this file type'} is not accepted; upload TXT, CSV, JSON, JSONL, XLSX, "
            "PDF, DOCX or audio"
        )
    if suffix in BINARY_SUFFIXES and data is None:
        raise IngestError(f"send {suffix} files as base64 data, not text")
    return parse_input(name=name, text=text, data=data, profile=profile, auto=auto)


def store(
    name: str,
    text: str,
    data: bytes | None = None,
    profile: str | None = None,
    auto: bool = False,
) -> UploadedSource:
    imported = parse_upload(name, text, data, profile, auto)
    entry = UploadedSource(
        id="up-" + uuid.uuid4().hex[:10],
        name=Path(name).name,
        suffix=Path(name).suffix.lower(),
        size=len(data) if data is not None else len(text.encode("utf-8")),
        conversations=imported.conversations,
        excluded=len(imported.rejected),
        blocked=imported.blocked,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        profile_id=imported.profile_id,
        mapping_version=imported.mapping_version,
        warnings=imported.warnings,
    )
    with _LOCK:
        _STORE[entry.id] = entry
    return entry


def get(upload_id: str | None) -> UploadedSource | None:
    if not upload_id:
        return None
    with _LOCK:
        return _STORE.get(upload_id)


def clear() -> None:
    with _LOCK:
        _STORE.clear()
