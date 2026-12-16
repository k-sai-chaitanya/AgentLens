"""XLSX decoding: one RawTable per worksheet, cells rendered exactly as the CSV export would."""

from __future__ import annotations

import io
from datetime import date, datetime
from typing import Any

from agentlens.ingest.decode.raw import RawDocument, RawTable
from agentlens.ingest.report import IngestError, Limits

_MISSING = 'XLSX input needs openpyxl: pip install -e "engine"'

_ROLE_TOKENS = frozenset({"role", "speaker", "sender", "author", "from", "participant"})
_TEXT_TOKENS = frozenset(
    {
        "message",
        "content",
        "content_(original)",
        "text",
        "body",
        "utterance",
        "what_was_said",
        "english",
    }
)
_HEADER_TOKENS = frozenset(
    {
        "conversation_id",
        "conv_id",
        "session",
        "session_id",
        "chat_id",
        "interaction_id",
        "call_id",
        "ticket_id",
        "id",
        "turn",
        "turn_id",
        "time",
        "date",
        "timestamp",
        "duration",
        "language",
        "transcript",
        "interaction_transcript",
    }
)


def _norm(value: str) -> str:
    return value.strip().lstrip("\ufeff").lower().replace(" ", "_").replace("-", "_")


def _find_header_row(rows: tuple[tuple[str, ...], ...]) -> int | None:
    """Find the row that looks like a column header, not the title or metadata above it."""
    for index, row in enumerate(rows[:40]):
        names = {_norm(cell) for cell in row if cell.strip()}
        if not names:
            continue
        has_role = bool(names & _ROLE_TOKENS)
        has_text = bool(names & _TEXT_TOKENS) or any(name.endswith("transcript") for name in names)
        if has_role and has_text:
            return index
        if has_text and len(names & _HEADER_TOKENS) >= 2:
            return index
    return None


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value).strip()


def decode_xlsx(data: bytes, *, name: str, limits: Limits) -> RawDocument:
    if len(data) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    try:
        from openpyxl import load_workbook  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover - only on a broken install
        raise IngestError(_MISSING) from exc

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # zipfile, XML and OSError all mean "not a workbook"
        raise IngestError(f"{name} is not a readable .xlsx workbook") from exc

    tables: list[RawTable] = []
    try:
        for sheet in book.worksheets:
            rows = tuple(
                tuple(_cell(value) for value in row)
                for row in sheet.iter_rows(values_only=True)
                if any(_cell(value) for value in row)
            )
            if rows:
                tables.append(
                    RawTable(
                        rows=rows,
                        name=sheet.title,
                        header=True,
                        header_row=_find_header_row(rows),
                    )
                )
    finally:
        book.close()
    if not tables:
        raise IngestError(f"{name} contains no non-empty worksheet")
    return RawDocument(format="xlsx", name=name, tables=tuple(tables))


__all__ = ["decode_xlsx"]
