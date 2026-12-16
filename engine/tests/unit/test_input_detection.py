"""Content detection and the fail-closed audio path."""

from __future__ import annotations

import io

import pytest
from docx import Document

from agentlens.ingest.decode import decode_document, detect_format
from agentlens.ingest.report import IngestError
from tests.unit.pdf_builder import build_pdf


def _docx(paragraphs: list[str]) -> bytes:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_pdf_is_detected_from_content_even_when_named_txt() -> None:
    data = build_pdf(["User: hello", "Assistant: hi there"])

    detected = detect_format(data, "notes.txt")
    decoded = decode_document(data, name="notes.txt")

    assert detected.format == "pdf"
    assert detected.binary is True
    assert decoded.document.format == "pdf"
    assert "User: hello" in decoded.document.text


def test_docx_is_detected_from_the_ooxml_part() -> None:
    data = _docx(["User: hello", "Assistant: hi there"])

    detected = detect_format(data, "transcript.bin")
    decoded = decode_document(data, name="transcript.bin")

    assert detected.format == "docx"
    assert decoded.document.format == "docx"
    assert len(decoded.document.lines) == 2


def test_csv_json_and_text_are_separated_by_structure() -> None:
    csv = b"conversation_id,role,message\na,user,hi\na,assistant,ok\na,user,but"
    assert detect_format(csv).format == "csv"
    assert detect_format(b'{"conversations": []}', "x.json").format == "json"
    assert detect_format(b'{"a": 1}\n{"a": 2}\n', "x.jsonl").format == "jsonl"
    assert detect_format(b"User: hi\nAssistant: hello\n", "x.txt").format == "text"


def test_audio_is_detected_and_decoding_fails_closed() -> None:
    data = b"ID3\x03\x00\x00\x00\x00\x00\x00"

    detected = detect_format(data, "call.mp3")
    assert detected.format == "audio"

    with pytest.raises(IngestError, match="audioTranscriptions"):
        decode_document(data, name="call.mp3")


def test_a_zip_that_is_not_ooxml_is_refused() -> None:
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("notes.txt", "hello")
    data = buffer.getvalue()

    assert detect_format(data, "bundle.zip").format == "zip"
    with pytest.raises(IngestError, match="zip archive"):
        decode_document(data, name="bundle.zip")
