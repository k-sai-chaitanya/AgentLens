"""Format-neutral raw documents.

A decoder's only job is to turn bytes into one of these structures; it must not interpret what a
conversation is. Mapping profiles do the interpretation, which is what lets a new layout be a config
change instead of a new adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Block kinds a text-like decoder can emit. Mapping treats them as text; the kind is provenance.
LINE = "line"
HEADING = "heading"
TABLE_ROW = "table_row"


@dataclass(frozen=True, slots=True)
class RawTable:
    """A rectangular table. The first row is the header when `header` is true."""

    rows: tuple[tuple[str, ...], ...]
    name: str | None = None
    header: bool = True
    #: 0-based row index of the header. Workbooks often put a title and metadata above it.
    header_row: int | None = None

    @property
    def header_index(self) -> int:
        return 0 if self.header_row is None else self.header_row

    @property
    def headers(self) -> tuple[str, ...]:
        if not self.rows:
            return ()
        index = self.header_index
        if index >= len(self.rows):
            return ()
        return self.rows[index] if self.header else tuple(
            f"column_{position + 1}" for position in range(len(self.rows[index]))
        )

    @property
    def body(self) -> tuple[tuple[str, ...], ...]:
        if not self.header:
            return self.rows
        return self.rows[self.header_index + 1 :]


@dataclass(frozen=True, slots=True)
class RawLine:
    """One extracted line with enough location to send a reader back to the source."""

    text: str
    kind: str = LINE
    page: int | None = None
    paragraph: int | None = None
    table: int | None = None
    row: int | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    speaker: str | None = None


@dataclass(frozen=True, slots=True)
class RawDocument:
    """What a decoder produced. Exactly one of `tables`, `lines` or `document` is populated."""

    format: str
    name: str
    tables: tuple[RawTable, ...] = ()
    lines: tuple[RawLine, ...] = ()
    document: Any = None
    pages: int = 0
    warnings: tuple[str, ...] = ()
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        """The line view as plain text, which is what the speaker-prefix profile reads."""
        return "\n".join(line.text for line in self.lines)

    @property
    def character_count(self) -> int:
        if self.lines:
            return sum(len(line.text) for line in self.lines)
        if self.tables:
            return sum(len(cell) for table in self.tables for row in table.rows for cell in row)
        return 0

    def plain_text(self) -> str:
        """Lines and table rows as one plain-text view.

        This is for a document read as reference context (a brief attachment), not for mapping
        conversations: nothing is interpreted, each table row becomes `cell | cell`.
        """
        blocks: list[str] = []
        if self.lines:
            blocks.append("\n".join(line.text for line in self.lines))
        for table in self.tables:
            rows = [" | ".join(cell for cell in row).rstrip(" |") for row in table.rows]
            joined = "\n".join(row for row in rows if row.strip())
            if joined:
                blocks.append(joined)
        return "\n\n".join(block for block in blocks if block.strip())

    def to_summary(self) -> dict[str, object]:
        return {
            "format": self.format,
            "name": self.name,
            "tables": len(self.tables),
            "lines": len(self.lines),
            "pages": self.pages,
            "characters": self.character_count,
            "warnings": list(self.warnings),
        }


__all__ = [
    "HEADING",
    "LINE",
    "TABLE_ROW",
    "RawDocument",
    "RawLine",
    "RawTable",
]
