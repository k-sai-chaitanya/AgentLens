"""JSON and JSONL decoding. The tree is kept intact for path-based mapping."""

from __future__ import annotations

import json
from typing import Any

from agentlens.ingest.decode.raw import RawDocument
from agentlens.ingest.report import IngestError, Limits


def decode_json(text: str, *, name: str, limits: Limits) -> RawDocument:
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    try:
        document: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestError(f"invalid JSON at line {exc.lineno}: {exc.msg}") from exc
    return RawDocument(format="json", name=name, document=document)


def decode_jsonl(text: str, *, name: str, limits: Limits) -> RawDocument:
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    records: list[Any] = []
    rejected: list[str] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            rejected.append(f"line {line_number}: {exc.msg}")
    if not records:
        raise IngestError("JSONL file contains no JSON records")
    return RawDocument(
        format="jsonl",
        name=name,
        document=records,
        warnings=tuple(rejected),
    )


__all__ = ["decode_json", "decode_jsonl"]
