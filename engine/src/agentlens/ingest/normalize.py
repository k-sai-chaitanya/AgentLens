"""Turning adapter output into validated conversations, and recognising duplicates.

Duplicate detection is by content, not by identifier: the same conversation exported twice under
two ids is still one conversation for evaluation purposes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from agentlens.domain.conversation import Conversation, Role, SourceKind, Turn


@dataclass(frozen=True, slots=True)
class ParsedTurn:
    """A turn as an adapter found it, before indexes are assigned.

    Optional fields mirror `Turn`; an adapter that did not see the value leaves it `None`.
    """

    role: Role
    text: str
    tool_name: str | None = None
    retrieved_context: str | None = None
    tool_payload: str | None = None
    latency_ms: int | None = None
    tokens: int | None = None
    timestamp: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None


def make_conversation(
    conversation_id: str,
    turns: Iterable[ParsedTurn],
    *,
    source_ref: str,
    agent_id: str | None = None,
    agent_version: str | None = None,
    intent: str | None = None,
    metadata: dict[str, str] | None = None,
    source: SourceKind = SourceKind.UPLOAD,
    platform_run_id: str | None = None,
    platform_trace_id: str | None = None,
    feedback: str | None = None,
    reference_answer: str | None = None,
    started_at: str | None = None,
) -> Conversation:
    """Index and validate turns into a `Conversation`.

    Raises:
        ValueError: if there are no turns, a turn is empty, or a tool turn has no tool name.
    """
    indexed = tuple(
        Turn(
            index=index,
            role=turn.role,
            text=turn.text.strip(),
            tool_name=turn.tool_name,
            retrieved_context=turn.retrieved_context,
            tool_payload=turn.tool_payload,
            latency_ms=turn.latency_ms,
            tokens=turn.tokens,
            timestamp=turn.timestamp,
            start_ms=turn.start_ms,
            end_ms=turn.end_ms,
        )
        for index, turn in enumerate(turns, start=1)
    )
    return Conversation(
        conversation_id=conversation_id.strip(),
        turns=indexed,
        source_ref=source_ref,
        agent_id=agent_id,
        agent_version=agent_version,
        intent=intent,
        metadata=metadata or {},
        source=source,
        platform_run_id=platform_run_id,
        platform_trace_id=platform_trace_id,
        feedback=feedback,
        reference_answer=reference_answer,
        started_at=started_at,
    )


def content_hash(conversation: Conversation) -> str:
    """Hash the conversation content, ignoring identifiers and metadata.

    Two exports of the same conversation produce the same hash; an edit produces a different one.
    """
    payload = [[turn.role.value, turn.text, turn.tool_name] for turn in conversation.turns]
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Deduplicator:
    """Remembers conversation hashes seen in one import batch."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def is_duplicate(self, conversation: Conversation) -> bool:
        return content_hash(conversation) in self._seen

    def remember(self, conversation: Conversation) -> None:
        self._seen.add(content_hash(conversation))

    def __len__(self) -> int:
        return len(self._seen)
