"""CSV/TSV decoding. No header interpretation: the mapping profile owns that."""

from __future__ import annotations

import csv
import io

from agentlens.ingest.decode.raw import RawDocument, RawTable
from agentlens.ingest.report import IngestError, Limits


def decode_csv(text: str, *, name: str, limits: Limits) -> RawDocument:
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")

    sample = text.lstrip("\ufeff")
    try:
        dialect: csv.Dialect | type[csv.Dialect] = csv.Sniffer().sniff(
            sample[:8192], delimiters=",;\t|"
        )
    except csv.Error:
        dialect = csv.excel

    rows = tuple(
        tuple(cell.strip() for cell in row)
        for row in csv.reader(io.StringIO(sample), dialect)
        if any(cell.strip() for cell in row)
    )
    if not rows:
        raise IngestError("CSV file is empty")
    return RawDocument(
        format="csv",
        name=name,
        tables=(RawTable(rows=rows, name=None, header=True),),
    )


__all__ = ["decode_csv"]
