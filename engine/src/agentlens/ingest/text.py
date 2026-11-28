"""Pasted and plain-text transcripts.

Format: one `Speaker: message` per line, conversations separated by a line of three or more dashes.
A line that does not start with a known speaker continues the previous message, which is how
transcripts with wrapped or multi-paragraph messages are written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from agentlens.domain.conversation import Role, SourceKind
from agentlens.ingest.build import PendingConversation, build_result
from agentlens.ingest.normalize import ParsedTurn
from agentlens.ingest.report import ImportResult, IngestError, Limits, Rejected
from agentlens.ingest.roles import resolve_role

_SEPARATOR = re.compile(r"^\s*-{3,}\s*$")
_SPEAKER = re.compile(r"^\s*(?P<speaker>[A-Za-z]+(?:\[[^\]]+\])?)\s*:\s*(?P<text>.*)$")


@dataclass(slots=True)
class _OpenTurn:
    role: Role
    tool_name: str | None
    lines: list[str]


def parse_text(
    text: str,
    *,
    source_ref: str = "paste",
    limits: Limits | None = None,
) -> ImportResult:
    """Parse pasted text into conversations.

    Raises:
        IngestError: when the input is empty, larger than the limit, or contains a chunk with text
            before the first speaker.
    """
    limits = limits or Limits()
    if not text.strip():
        raise IngestError("input is empty")
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"input exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")

    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    for ordinal, (start_line, lines) in enumerate(_split_chunks(text), start=1):
        conversation_id = f"{source_ref}#{ordinal}"
        turns, error = _parse_chunk(lines)
        if error is not None:
            rejected.append(Rejected(f"conversation {conversation_id!r}: {error}", start_line))
            continue
        pending.append(
            PendingConversation(
                conversation_id=conversation_id,
                turns=turns,
                source_line=start_line,
                source=SourceKind.PASTE,
            )
        )

    result = build_result(pending, source_ref=source_ref, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
    )


def _split_chunks(text: str) -> list[tuple[int, list[tuple[int, str]]]]:
    chunks: list[tuple[int, list[tuple[int, str]]]] = []
    current: list[tuple[int, str]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if _SEPARATOR.match(line):
            if current:
                chunks.append((current[0][0], current))
                current = []
            continue
        if current or line.strip():
            current.append((line_number, line))
    if current:
        chunks.append((current[0][0], current))
    return chunks


def _parse_chunk(lines: list[tuple[int, str]]) -> tuple[list[ParsedTurn], str | None]:
    turns: list[ParsedTurn] = []
    open_turn: _OpenTurn | None = None

    def flush() -> None:
        nonlocal open_turn
        if open_turn is None:
            return
        turns.append(
            ParsedTurn(
                role=open_turn.role,
                text="\n".join(open_turn.lines).strip(),
                tool_name=open_turn.tool_name,
            )
        )
        open_turn = None

    for line_number, line in lines:
        match = _SPEAKER.match(line)
        resolved = resolve_role(match.group("speaker")) if match else None
        if match and resolved is not None:
            flush()
            role, tool_name = resolved
            open_turn = _OpenTurn(role=role, tool_name=tool_name, lines=[match.group("text")])
            continue
        if open_turn is None:
            return [], f"line {line_number}: text before the first speaker"
        open_turn.lines.append(line)

    flush()
    if not turns:
        return [], "no messages"
    return turns, None
