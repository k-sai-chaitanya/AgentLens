"""PDF text-layer decoding.

A scanned PDF has no text layer. This decoder reports that as a warning instead of returning an
empty conversation; the caller turns it into a refusal, because OCR is a separate provider.
"""

from __future__ import annotations

import io

from agentlens.ingest.decode.raw import RawDocument, RawLine
from agentlens.ingest.report import IngestError, Limits

_MISSING = 'PDF input needs pypdf: pip install -e "engine[extract]"'


def decode_pdf(data: bytes, *, name: str, limits: Limits) -> RawDocument:
    if len(data) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - only on a broken install
        raise IngestError(_MISSING) from exc

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise IngestError(f"{name} is not a readable PDF") from exc
    if reader.is_encrypted:
        raise IngestError(f"{name} is encrypted; decrypt it before upload")

    lines: list[RawLine] = []
    warnings: list[str] = []
    page_count = len(reader.pages)
    for page_number, page in enumerate(reader.pages, start=1):
        if page_number > limits.max_pages:
            warnings.append(f"stopped after {limits.max_pages} pages")
            break
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # a malformed page must not hide the rest of the file
            warnings.append(f"page {page_number} could not be extracted: {type(exc).__name__}")
            continue
        for line in text.splitlines():
            if line.strip():
                lines.append(RawLine(text=line, page=page_number))

    if not lines:
        warnings.append(
            "PDF has no extractable text layer; it looks scanned and OCR is not configured"
        )
    if sum(len(line.text) for line in lines) > limits.max_extracted_chars:
        raise IngestError(
            f"{name} extracts more than {limits.max_extracted_chars:,} characters; split it first"
        )
    return RawDocument(
        format="pdf",
        name=name,
        lines=tuple(lines),
        pages=page_count,
        warnings=tuple(warnings),
    )


__all__ = ["decode_pdf"]
