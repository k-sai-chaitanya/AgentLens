"""Ingest outcomes: what was accepted, what was rejected and why, and when to stop the import.

Per-record problems become `Rejected` entries. File-level problems raise `IngestError`, because a
file that cannot be parsed at all should be refused rather than half-imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from agentlens.domain.conversation import Conversation

#: Above this share of invalid records the whole import is refused (prototype behaviour).
INVALID_RATIO_LIMIT: Final[float] = 0.20


class IngestError(ValueError):
    """A file-level refusal: unparseable input, missing columns, or too many records."""


@dataclass(frozen=True, slots=True)
class Limits:
    """Documented import limits. Every one of them is enforced, not decorative."""

    max_file_bytes: int = 10 * 1024 * 1024
    max_conversations: int = 2_000
    hard_max_conversations: int = 5_000
    max_turns: int = 200
    max_message_chars: int = 20_000
    #: Extraction limits. They bound a decoder before the conversation limits above are applied.
    max_pages: int = 500
    max_extracted_chars: int = 5_000_000
    max_audio_seconds: int = 1_800
    max_audio_bytes: int = 200 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Rejected:
    """One record that did not become a conversation."""

    reason: str
    source_line: int | None = None


@dataclass(frozen=True, slots=True)
class ImportResult:
    """The verifiable outcome of one import, plus the mapping provenance when one was used."""

    conversations: tuple[Conversation, ...]
    rejected: tuple[Rejected, ...]
    warnings: tuple[str, ...] = ()
    profile_id: str | None = None
    mapping_version: int | None = None
    source_format: str | None = None

    @property
    def conversation_count(self) -> int:
        return len(self.conversations)

    @property
    def turn_count(self) -> int:
        return sum(len(conversation.turns) for conversation in self.conversations)

    @property
    def invalid_ratio(self) -> float:
        total = self.conversation_count + len(self.rejected)
        return len(self.rejected) / total if total else 0.0

    @property
    def blocked(self) -> bool:
        """True when too much of the import was invalid for the rest to be trusted."""
        return self.invalid_ratio > INVALID_RATIO_LIMIT
