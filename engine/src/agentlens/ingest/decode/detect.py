"""Content-based format detection.

The suffix is a hint, never the decision. A PDF renamed to `.txt`, a DOCX with no extension, or a
JSON file called `.log` must be recognised from the bytes; a text file that merely starts with `{`
must not be forced through a JSON parser.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

from agentlens.ingest.report import IngestError

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

_TEXT_SUFFIXES = {".txt", ".text", ".log", ".md"}
_TABLE_SUFFIXES = {".csv", ".tsv"}
_JSON_SUFFIXES = {".json"}
_JSONL_SUFFIXES = {".jsonl", ".ndjson"}


@dataclass(frozen=True, slots=True)
class Detected:
    """The result of sniffing one file. `text` is populated only for text-like formats."""

    format: str
    confidence: str
    reason: str
    binary: bool = False
    text: str | None = None
    encoding: str | None = None


def _decode_text(data: bytes) -> tuple[str | None, str | None]:
    """Decode text, returning `(text, encoding)`. A BOM picks the codec before UTF-8 is tried."""
    if data.startswith(b"\xff\xfe"):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return None, None


def _zip_kind(data: bytes) -> Detected | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None

    def has(prefix: str) -> bool:
        return any(name.startswith(prefix) for name in names)

    if has("word/"):
        return Detected("docx", HIGH, "OOXML zip with a word/ part", binary=True)
    if has("xl/"):
        return Detected("xlsx", HIGH, "OOXML zip with an xl/ part", binary=True)
    if has("ppt/"):
        return Detected("pptx", HIGH, "OOXML zip with a ppt/ part", binary=True)
    return None


def _audio_kind(head: bytes) -> Detected | None:
    if head.startswith(b"ID3") or head[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        return Detected("audio", HIGH, "MPEG audio frame or ID3 tag", binary=True)
    if head.startswith(b"fLaC"):
        return Detected("audio", HIGH, "FLAC stream", binary=True)
    if head.startswith(b"OggS"):
        return Detected("audio", HIGH, "Ogg stream", binary=True)
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return Detected("audio", HIGH, "RIFF/WAVE stream", binary=True)
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in {b"M4A ", b"M4B ", b"mp42", b"isom", b"iso2", b"MP4 "}:
            return Detected("audio", MEDIUM, f"ISO base media file (brand {brand!r})", binary=True)
    return None


def _looks_like_jsonl(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    parsed = 0
    for line in lines[:20]:
        try:
            json.loads(line)
        except json.JSONDecodeError:
            return False
        parsed += 1
    return parsed >= 2


def _looks_like_csv(text: str, suffix: str) -> bool:
    sample = text.lstrip("\ufeff")
    first = sample.splitlines()[0] if sample.splitlines() else ""
    if suffix in {".csv", ".tsv"}:
        return True
    if first.count(",") < 1 and "\t" not in first and ";" not in first:
        return False
    try:
        dialect = csv.Sniffer().sniff(sample[:4096], delimiters=",;\t|")
    except csv.Error:
        return False
    rows = [row for row in csv.reader(io.StringIO(sample[:4096]), dialect) if any(row)]
    if len(rows) < 2:
        return False
    width = len(rows[0])
    return width >= 2 and all(len(row) == width for row in rows[:5])


def detect_format(data: bytes, name: str = "") -> Detected:
    """Return the most likely format for `data`, with the evidence behind the verdict."""
    if not data:
        raise IngestError("the file is empty")

    head = data[:65536]
    suffix = Path(name).suffix.lower()

    if head.startswith(b"%PDF-"):
        return Detected("pdf", HIGH, "PDF header %PDF-", binary=True)
    if head.startswith(b"PK\x03\x04"):
        kind = _zip_kind(data)
        if kind is not None:
            return kind
        return Detected("zip", HIGH, "zip archive with no recognised OOXML part", binary=True)
    audio = _audio_kind(head)
    if audio is not None:
        return audio
    if b"\x00" in head:
        return Detected("binary", MEDIUM, "NUL bytes outside a recognised container", binary=True)

    text, encoding = _decode_text(data)
    if text is None:
        return Detected("binary", LOW, "not valid UTF-8, UTF-16 or a recognised container", binary=True)
    if not text.strip():
        raise IngestError("the file contains no text")

    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith(("{", "[")):
        try:
            json.loads(text)
        except json.JSONDecodeError:
            if _looks_like_jsonl(text):
                return Detected(
                    "jsonl",
                    MEDIUM if suffix not in _JSONL_SUFFIXES else HIGH,
                    "every non-empty line is a JSON value",
                    text=text,
                    encoding=encoding,
                )
        else:
            return Detected(
                "json",
                HIGH if suffix in _JSON_SUFFIXES else MEDIUM,
                "the whole document parses as JSON",
                text=text,
                encoding=encoding,
            )

    if _looks_like_csv(text, suffix):
        return Detected(
            "csv",
            HIGH if suffix in _TABLE_SUFFIXES else MEDIUM,
            "delimited rows with a consistent field count",
            text=text,
            encoding=encoding,
        )

    confidence = HIGH if suffix in _TEXT_SUFFIXES or not suffix else MEDIUM
    reason = "UTF-8 text" if suffix in _TEXT_SUFFIXES else "text decoded from bytes"
    return Detected("text", confidence, reason, text=text, encoding=encoding)


__all__ = ["HIGH", "LOW", "MEDIUM", "Detected", "detect_format"]
