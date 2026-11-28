"""Shared validation for every adapter: limits, required roles, duplicates.

Adapters only parse. Everything that decides whether a parsed record is acceptable lives here, so
CSV, JSON and pasted text cannot drift apart in what they tolerate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from agentlens.domain.conversation import Conversation, SourceKind
from agentlens.ingest.normalize import ParsedTurn, content_hash, make_conversation
from agentlens.ingest.report import ImportResult, IngestError, Limits, Rejected


@dataclass(slots=True)
class PendingConversation:
    """A conversation an adapter has parsed but not yet validated.

    Optional fields default to the adapter's own source kind; a parser that read platform
    data sets `PLATFORM` and the join identifiers explicitly.
    """

    conversation_id: str
    turns: list[ParsedTurn]
    source_line: int | None = None
    agent_id: str | None = None
    agent_version: str | None = None
    intent: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    source: SourceKind = SourceKind.UPLOAD
    platform_run_id: str | None = None
    platform_trace_id: str | None = None
    feedback: str | None = None
    reference_answer: str | None = None
    started_at: str | None = None


def build_result(
    pending: Sequence[PendingConversation],
    *,
    source_ref: str,
    limits: Limits | None = None,
) -> ImportResult:
    """Validate parsed conversations into an `ImportResult`.

    Raises:
        IngestError: when the import contains more conversations than the configured limit.
    """
    limits = limits or Limits()
    accepted: list[Conversation] = []
    rejected: list[Rejected] = []
    seen: set[str] = set()

    for item in pending:
        label = f"conversation {item.conversation_id!r}"
        if not item.conversation_id.strip():
            rejected.append(Rejected("missing conversation_id", item.source_line))
            continue
        if not item.turns:
            rejected.append(Rejected(f"{label}: no turns", item.source_line))
            continue
        if len(item.turns) > limits.max_turns:
            rejected.append(
                Rejected(
                    f"{label}: {len(item.turns)} turns exceeds the {limits.max_turns}-turn limit",
                    item.source_line,
                )
            )
            continue
        oversized = [
            position
            for position, turn in enumerate(item.turns, start=1)
            if len(turn.text) > limits.max_message_chars
        ]
        if oversized:
            rejected.append(
                Rejected(
                    f"{label}: message {oversized[0]} exceeds {limits.max_message_chars:,} characters",
                    item.source_line,
                )
            )
            continue
        if any(not turn.text.strip() for turn in item.turns):
            rejected.append(Rejected(f"{label}: empty message", item.source_line))
            continue

        conversation = make_conversation(
            item.conversation_id,
            item.turns,
            source_ref=source_ref,
            agent_id=item.agent_id,
            agent_version=item.agent_version,
            intent=item.intent,
            metadata=item.metadata,
            source=item.source,
            platform_run_id=item.platform_run_id,
            platform_trace_id=item.platform_trace_id,
            feedback=item.feedback,
            reference_answer=item.reference_answer,
            started_at=item.started_at,
        )
        if not conversation.has_user_and_assistant:
            rejected.append(
                Rejected(f"{label}: needs at least one user turn and one assistant turn", item.source_line)
            )
            continue
        digest = content_hash(conversation)
        if digest in seen:
            rejected.append(Rejected(f"{label}: duplicate of an earlier conversation", item.source_line))
            continue

        seen.add(digest)
        accepted.append(conversation)

    if len(accepted) > limits.max_conversations:
        raise IngestError(
            f"import contains {len(accepted)} conversations; the limit is {limits.max_conversations:,} "
            f"(hard maximum {limits.hard_max_conversations:,}). Split the file and import in batches."
        )

    return ImportResult(conversations=tuple(accepted), rejected=tuple(rejected))
