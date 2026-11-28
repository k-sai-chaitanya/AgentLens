"""XLSX import: one worksheet per transcript export.

The Maruti workbook stores one call per sheet — a metadata preamble, a `Turn,Time,Speaker,...`
header, then one row per turn — which is the same layout as the CSV export. So this adapter does no
parsing of its own: it reads every worksheet into rows and hands them to
`transcript_export.parse_tables`. `Index`-style sheets carry no transcript header and are dropped
there, which is why a workbook can be uploaded whole.

Workbooks are binary, so callers pass bytes (or a path); nothing here decodes text.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from agentlens.ingest.report import ImportResult, IngestError, Limits
from agentlens.ingest.transcript_export import parse_tables

_MISSING_DEPENDENCY = (
    'XLSX input needs the openpyxl package: pip install -e "engine" (or pip install openpyxl)'
)


def parse_xlsx(
    data: bytes | Path,
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult:
    """Parse every worksheet in a workbook as a transcript export.

    Raises:
        IngestError: when the file is over the size limit, is not a readable workbook, or contains
            no worksheet with a transcript header.
    """
    limits = limits or Limits()
    if isinstance(data, Path):
        if not data.is_file():
            raise IngestError(f"file not found: {data}")
        if data.stat().st_size > limits.max_file_bytes:
            raise IngestError(_too_large(limits))
        source: Any = data
    else:
        if len(data) > limits.max_file_bytes:
            raise IngestError(_too_large(limits))
        source = io.BytesIO(data)

    load_workbook = _load_workbook()
    try:
        book = load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:  # zipfile.BadZipFile, InvalidFileException, KeyError, OSError
        raise IngestError(f"{source_ref} is not a readable .xlsx workbook") from exc

    tables: list[tuple[str | None, Sequence[Sequence[str]]]] = []
    try:
        for sheet in book.worksheets:
            tables.append((sheet.title, [_cells(row) for row in sheet.iter_rows(values_only=True)]))
    finally:
        book.close()

    imported = parse_tables(tables, source_ref=source_ref, limits=limits)
    if imported is None:
        raise IngestError(
            f"{source_ref} has no worksheet with a transcript header (a row containing "
            "Turn and Speaker)"
        )
    return imported


def _load_workbook() -> Any:
    try:
        from openpyxl import load_workbook  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover - only reachable on a broken install
        raise IngestError(_MISSING_DEPENDENCY) from exc
    return load_workbook


def _too_large(limits: Limits) -> str:
    return f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit"


def _cells(row: Sequence[Any]) -> list[str]:
    return [_cell(value) for value in row]


def _cell(value: Any) -> str:
    """Render a cell the way the CSV export would spell it, so one block parser serves both."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value).strip()
