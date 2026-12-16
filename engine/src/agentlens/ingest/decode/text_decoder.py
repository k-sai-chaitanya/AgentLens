"""Plain-text decoding: one line per source line, with no speaker interpretation."""

from __future__ import annotations

from agentlens.ingest.decode.raw import RawDocument, RawLine
from agentlens.ingest.report import IngestError, Limits


def decode_text(text: str, *, name: str, limits: Limits) -> RawDocument:
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    if not text.strip():
        raise IngestError("input is empty")
    lines = tuple(RawLine(text=line) for line in text.splitlines())
    return RawDocument(format="text", name=name, lines=lines)


__all__ = ["decode_text"]
