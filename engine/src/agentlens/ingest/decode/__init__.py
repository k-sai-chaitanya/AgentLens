"""Decoder registry: bytes in, a format-neutral RawDocument out."""

from __future__ import annotations

from dataclasses import dataclass

from agentlens.ingest.decode.audio_decoder import decode_audio
from agentlens.ingest.decode.csv_decoder import decode_csv
from agentlens.ingest.decode.detect import Detected, detect_format
from agentlens.ingest.decode.docx_decoder import decode_docx
from agentlens.ingest.decode.json_decoder import decode_json, decode_jsonl
from agentlens.ingest.decode.pdf_decoder import decode_pdf
from agentlens.ingest.decode.raw import RawDocument, RawLine, RawTable
from agentlens.ingest.decode.text_decoder import decode_text
from agentlens.ingest.decode.xlsx_decoder import decode_xlsx
from agentlens.ingest.report import IngestError, Limits
from agentlens.ingest.transcribe import TranscriptionProvider


@dataclass(frozen=True, slots=True)
class Decoded:
    detected: Detected
    document: RawDocument


def decode_document(
    data: bytes,
    *,
    name: str = "upload",
    text: str | None = None,
    limits: Limits | None = None,
    transcription_provider: TranscriptionProvider | None = None,
) -> Decoded:
    """Detect the format and decode it into a RawDocument.

    Args:
        data: the file bytes. Text callers may pass UTF-8 bytes.
        name: the original file name, used only as a detection hint and in messages.
        text: an already-decoded text view, when the caller has one.
        limits: extraction limits; defaults to `Limits()`.

    Raises:
        IngestError: for an unsupported or unreadable file.
    """
    limits = limits or Limits()
    detected = detect_format(data, name)
    fmt = detected.format

    if fmt == "pdf":
        document = decode_pdf(data, name=name, limits=limits)
    elif fmt == "docx":
        document = decode_docx(data, name=name, limits=limits)
    elif fmt == "xlsx":
        document = decode_xlsx(data, name=name, limits=limits)
    elif fmt == "audio":
        document = decode_audio(
            data, name=name, limits=limits, provider=transcription_provider
        )
    elif fmt == "csv":
        document = decode_csv(text or detected.text or "", name=name, limits=limits)
    elif fmt == "json":
        document = decode_json(text or detected.text or "", name=name, limits=limits)
    elif fmt == "jsonl":
        document = decode_jsonl(text or detected.text or "", name=name, limits=limits)
    elif fmt == "text":
        document = decode_text(text or detected.text or "", name=name, limits=limits)
    elif fmt == "pptx":
        raise IngestError(f"{name} is a .pptx; presentations are not a conversation source")
    elif fmt == "zip":
        raise IngestError(f"{name} is a zip archive; extract the conversation files first")
    else:
        raise IngestError(f"{name} is binary and its format was not recognised")

    return Decoded(detected=detected, document=document)


__all__ = [
    "Decoded",
    "Detected",
    "RawDocument",
    "RawLine",
    "RawTable",
    "decode_document",
]
