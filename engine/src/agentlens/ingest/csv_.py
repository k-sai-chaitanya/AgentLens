"""CSV import: one message per row, grouped by conversation identifier.

Parsing uses the standard `csv` module, so quoted commas, embedded newlines and doubled quotes work.
Column names are matched through an alias table, which is what the console's column-mapping step
shows the user. Files without canonical headers are offered to the transcript-export adapter first.
"""

from __future__ import annotations

import csv
import io

from agentlens.ingest.build import PendingConversation, build_result
from agentlens.ingest.normalize import ParsedTurn
from agentlens.ingest.report import ImportResult, IngestError, Limits, Rejected
from agentlens.ingest.roles import resolve_role
from agentlens.ingest.transcript_export import parse_transcript_export

_ALIASES: dict[str, tuple[str, ...]] = {
    "conversation_id": ("conversation_id", "conv_id", "session", "session_id", "chat_id", "id"),
    "role": ("role", "speaker", "sender", "author"),
    "message": ("message", "content", "text", "utterance"),
    "agent_id": ("agent_id", "agent"),
    "agent_version": ("agent_version", "version", "ver"),
    "intent": ("intent", "topic"),
    # Optional source data (Phase 6): absent cells stay absent; a present-but-malformed numeric
    # cell rejects the row rather than silently dropping the capability it would carry.
    "retrieved_context": ("retrieved_context", "retrieval_context", "context"),
    "tool_payload": ("tool_payload", "tool_output", "payload"),
    "latency_ms": ("latency_ms", "latency", "response_time_ms"),
    "tokens": ("tokens", "token_count", "tokens_used"),
    "user_feedback": ("user_feedback", "feedback", "rating"),
    "started_at": ("started_at", "start_time", "conversation_start"),
    "reference_answer": ("reference_answer", "reference", "expected_answer"),
}

_REQUIRED: tuple[str, ...] = ("conversation_id", "role", "message")


def _normalise_header(value: str) -> str:
    return value.strip().lstrip("\ufeff").lower().replace(" ", "_").replace("-", "_")


def parse_csv(
    text: str,
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult:
    """Parse a CSV export into conversations.

    Raises:
        IngestError: for an empty file, input over the size limit, or missing required columns.
    """
    limits = limits or Limits()
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")

    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise IngestError("CSV file is empty") from exc

    positions = _column_positions(header)
    missing = [name for name in _REQUIRED if name not in positions]
    if missing:
        # A platform transcript export (metadata preamble + one row per turn) is still a CSV; only
        # fall back to the canonical error when the file is not one of those.
        exported = parse_transcript_export(text, source_ref=source_ref, limits=limits)
        if exported is not None:
            return exported
        accepted = ", ".join(_ALIASES[name][0] for name in missing)
        raise IngestError(f"missing required columns: {', '.join(missing)} (expected names like: {accepted})")

    pending: dict[str, PendingConversation] = {}
    rejected: list[Rejected] = []
    for row in reader:
        line_number = reader.line_num
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            rejected.append(
                Rejected(f"row has {len(row)} fields; header has {len(header)}", line_number)
            )
            continue

        conversation_id = _cell(row, positions, "conversation_id")
        role_label = _cell(row, positions, "role")
        message = _cell(row, positions, "message")

        if not conversation_id:
            rejected.append(Rejected("missing conversation_id", line_number))
            continue
        resolved = resolve_role(role_label)
        if resolved is None:
            rejected.append(Rejected(f"unknown role {role_label!r}", line_number))
            continue
        if not message:
            rejected.append(Rejected("empty message", line_number))
            continue

        role, tool_name = resolved

        latency = _optional_int(_cell(row, positions, "latency_ms"), "latency_ms", line_number)
        if isinstance(latency, str):
            rejected.append(Rejected(latency, line_number))
            continue
        tokens = _optional_int(_cell(row, positions, "tokens"), "tokens", line_number)
        if isinstance(tokens, str):
            rejected.append(Rejected(tokens, line_number))
            continue

        item = pending.setdefault(
            conversation_id,
            PendingConversation(
                conversation_id=conversation_id,
                turns=[],
                source_line=line_number,
                agent_id=_cell(row, positions, "agent_id") or None,
                agent_version=_cell(row, positions, "agent_version") or None,
                intent=_cell(row, positions, "intent") or None,
                feedback=_cell(row, positions, "user_feedback") or None,
                started_at=_cell(row, positions, "started_at") or None,
                reference_answer=_cell(row, positions, "reference_answer") or None,
            ),
        )
        item.turns.append(
            ParsedTurn(
                role=role,
                text=message,
                tool_name=tool_name,
                retrieved_context=_cell(row, positions, "retrieved_context") or None,
                tool_payload=_cell(row, positions, "tool_payload") or None,
                latency_ms=latency,
                tokens=tokens,
            )
        )

    result = build_result(list(pending.values()), source_ref=source_ref, limits=limits)
    return ImportResult(conversations=result.conversations, rejected=tuple(rejected) + result.rejected)


def _column_positions(header: list[str]) -> dict[str, int]:
    positions: dict[str, int] = {}
    for position, raw in enumerate(header):
        name = _normalise_header(raw)
        for canonical, aliases in _ALIASES.items():
            if name in aliases and canonical not in positions:
                positions[canonical] = position
    return positions


def _cell(row: list[str], positions: dict[str, int], name: str) -> str:
    position = positions.get(name)
    return row[position].strip() if position is not None and position < len(row) else ""


def _optional_int(raw: str, column: str, line_number: int) -> int | str | None:
    """Parse one optional numeric cell.

    An empty cell is absent (`None`). A non-empty cell that is not a whole number returns a
    rejection reason, because silently dropping it would drop the capability it carries.
    """
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return f"line {line_number}: {column} {raw!r} is not a whole number"
