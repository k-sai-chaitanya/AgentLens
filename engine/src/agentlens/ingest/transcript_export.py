"""Maruti transcript exports: a metadata preamble, then one row per turn.

The export is a CSV file, but not a table of canonical columns:

    Transcript 01  |  2026-09-01  09:54:18 IST  |  Interested + Frustrated  |  Hindi,,,,,,
    Interaction ID,20260901/7e3d8198-09:54:18-6e7c8326,,,,,,
    ...
    Turn,Time,Speaker,Lang,State,Content (original),English
    1,00:00,Bot,Hindi,start,"...","..."

A file can hold several transcripts back to back. `csv_.parse_csv` only calls into this module when
the canonical headers are missing, so an ordinary table is never reinterpreted. The English column is
a translation; it is used only when the original turn text is empty.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from agentlens.ingest.build import PendingConversation, build_result
from agentlens.ingest.normalize import ParsedTurn
from agentlens.ingest.report import ImportResult, Limits, Rejected
from agentlens.ingest.roles import resolve_role

_TITLE = re.compile(r"^transcript\b", re.IGNORECASE)
_ID_KEYS = ("interaction id", "conversation id", "session id", "call id")
_MESSAGE_NAMES = ("content_(original)", "content", "original", "utterance")
_FALLBACK_NAMES = ("english", "translation")


@dataclass(slots=True)
class _Block:
    """One transcript: the preamble it carried, its turn rows, and per-row rejections."""

    label: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    positions: dict[str, int] | None = None
    turns: list[ParsedTurn] = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)
    source_line: int | None = None


def parse_transcript_export(
    text: str,
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult | None:
    """Convert a transcript export into canonical conversations.

    Returns None when the file does not contain a transcript header, so the caller can report the
    canonical missing-columns error instead of guessing.
    """
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    return parse_tables([(None, rows)], source_ref=source_ref, limits=limits)


def parse_tables(
    tables: Sequence[tuple[str | None, Sequence[Sequence[str]]]],
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult | None:
    """Convert one or more row tables (a CSV file, or one worksheet per table) into conversations.

    The workbook case is why the label exists: a worksheet that carries no title row still needs a
    stable conversation id, and its sheet name is the natural one.
    """
    blocks: list[_Block] = []
    for label, rows in tables:
        blocks.extend(_split_blocks([list(row) for row in rows], default_label=label or ""))
    if not blocks:
        return None

    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    for ordinal, block in enumerate(blocks, start=1):
        rejected.extend(block.rejected)
        pending.append(
            PendingConversation(
                conversation_id=_conversation_id(block, ordinal),
                turns=block.turns,
                source_line=block.source_line,
                metadata=dict(block.metadata),
            )
        )

    result = build_result(pending, source_ref=source_ref, limits=limits)
    return ImportResult(conversations=result.conversations, rejected=tuple(rejected) + result.rejected)


def _split_blocks(rows: list[list[str]], default_label: str = "") -> list[_Block]:
    blocks: list[_Block] = []
    current = _Block(label=default_label)
    for line, row in enumerate(rows, start=1):
        if not any(cell.strip() for cell in row):
            continue

        if _TITLE.match(row[0].strip()):
            if current.positions is not None or current.turns:
                blocks.append(current)
                current = _Block(label=default_label)
            current.label = row[0].strip().rstrip(",").strip()
            continue

        positions = _header_positions(row)
        if positions is not None:
            if current.positions is not None:
                blocks.append(current)
                current = _Block(label=default_label)
            current.positions = positions
            continue

        if current.positions is None:
            key = row[0].strip()
            value = row[1].strip() if len(row) > 1 else ""
            if key and value:
                current.metadata[key] = value
            continue

        _read_turn(row, line, current)

    if current.positions is not None or current.turns:
        blocks.append(current)
    return blocks


def _read_turn(row: list[str], line: int, block: _Block) -> None:
    assert block.positions is not None
    if block.source_line is None:
        block.source_line = line
    if not row[0].strip().isdigit():
        block.rejected.append(Rejected(f"unrecognised row {row[0].strip()!r}", line))
        return

    speaker = _cell(row, block.positions.get("speaker"))
    resolved = resolve_role(speaker)
    if resolved is None:
        block.rejected.append(Rejected(f"unknown role {speaker!r}", line))
        return

    message = _cell(row, block.positions.get("message"))
    if not message:
        message = _cell(row, block.positions.get("fallback"))
    if not message:
        block.rejected.append(Rejected("empty message", line))
        return

    role, tool_name = resolved
    block.turns.append(ParsedTurn(role=role, text=message, tool_name=tool_name))


def _header_positions(row: list[str]) -> dict[str, int] | None:
    """Map the canonical names to column positions when this row is a transcript header."""
    names = [_normalise(cell) for cell in row]
    if "speaker" not in names or "turn" not in names:
        return None
    message = _first_present(names, _MESSAGE_NAMES)
    fallback = _first_present(names, _FALLBACK_NAMES)
    if message is None and fallback is None:
        return None
    positions = {"speaker": names.index("speaker")}
    if message is not None:
        positions["message"] = message
    if fallback is not None:
        positions["fallback"] = fallback
    return positions


def _first_present(names: list[str], wanted: tuple[str, ...]) -> int | None:
    for name in wanted:
        if name in names:
            return names.index(name)
    return None


def _normalise(value: str) -> str:
    return value.strip().lstrip("\ufeff").lower().replace(" ", "_").replace("-", "_")


def _cell(row: list[str], position: int | None) -> str:
    return row[position].strip() if position is not None and position < len(row) else ""


def _conversation_id(block: _Block, ordinal: int) -> str:
    for key, value in block.metadata.items():
        if key.strip().lower() in _ID_KEYS and value.strip():
            return _slug(value)
    if block.label:
        return _slug(block.label)
    return f"transcript-{ordinal:02d}"


def _slug(value: str) -> str:
    """Keep the id readable and safe as a URL path segment."""
    return re.sub(r"[/\\|\s]+", "-", value.strip()).strip("-")
