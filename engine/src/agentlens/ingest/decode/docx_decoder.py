"""DOCX decoding: paragraphs as lines and tables as RawTables.

DOCX has no stable page numbers, so provenance is paragraph and table index. Both are kept because
a transcript is often a table (`Speaker | Time | Message`) inside an otherwise prose document.
"""

from __future__ import annotations

import io

from agentlens.ingest.decode.raw import HEADING, LINE, RawDocument, RawLine, RawTable
from agentlens.ingest.report import IngestError, Limits

_MISSING = 'DOCX input needs python-docx: pip install -e "engine[extract]"'


def decode_docx(data: bytes, *, name: str, limits: Limits) -> RawDocument:
    if len(data) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    try:
        from docx import Document as DocxDocument
    except ImportError as exc:  # pragma: no cover - only on a broken install
        raise IngestError(_MISSING) from exc

    try:
        document = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise IngestError(f"{name} is not a readable .docx document") from exc

    lines: list[RawLine] = []
    for index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style is not None else "") or ""
        kind = HEADING if style.lower().startswith(("heading", "title")) else LINE
        lines.append(RawLine(text=text, kind=kind, paragraph=index))

    tables: list[RawTable] = []
    for table_index, table in enumerate(document.tables, start=1):
        rows = tuple(tuple(cell.text.strip() for cell in row.cells) for row in table.rows)
        if any(any(cell for cell in row) for row in rows):
            tables.append(RawTable(rows=rows, name=f"table-{table_index}", header=True))

    if not lines and not tables:
        raise IngestError(f"{name} contains no paragraphs or tables")
    characters = sum(len(line.text) for line in lines) + sum(
        len(cell) for table in tables for row in table.rows for cell in row
    )
    if characters > limits.max_extracted_chars:
        raise IngestError(
            f"{name} extracts more than {limits.max_extracted_chars:,} characters; split it first"
        )
    return RawDocument(
        format="docx",
        name=name,
        lines=tuple(lines),
        tables=tuple(tables),
    )


__all__ = ["decode_docx"]
