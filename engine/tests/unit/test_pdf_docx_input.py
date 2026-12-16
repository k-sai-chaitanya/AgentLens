"""PDF and DOCX are real inputs: extract, suggest, map and preview."""

from __future__ import annotations

import io

import pytest
from docx import Document

from agentlens.ingest.decode import decode_document
from agentlens.ingest.parse import inspect_document
from agentlens.ingest.report import IngestError
from tests.unit.pdf_builder import build_pdf

LINES = [
    "Customer: My VPN keeps dropping every few minutes.",
    "Bot: Reinstall the GlobalConnect client and sign in again.",
    "Customer: That did not help; it still drops.",
    "Bot: Please share the error code shown on screen.",
]


def _docx_paragraphs(paragraphs: list[str]) -> bytes:
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_a_text_layer_pdf_becomes_a_conversation() -> None:
    inspection = inspect_document(name="call.pdf", data=build_pdf(LINES))

    assert inspection.detected.format == "pdf"
    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.mode == "lines"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1
    assert [turn.role.value for turn in inspection.imported.conversations[0].turns] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_a_docx_with_a_heading_skips_the_preamble_and_maps_the_turns() -> None:
    data = _docx_paragraphs(["Support call transcript", *LINES])

    inspection = inspect_document(name="call.docx", data=data)

    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1
    assert any("skipped 1 line" in warning for warning in inspection.imported.warnings)


def test_a_docx_table_with_speaker_and_message_is_mapped_as_a_table() -> None:
    document = Document()
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Speaker"
    table.rows[0].cells[1].text = "Message"
    for speaker, message in [
        ("Customer", "My VPN drops every few minutes"),
        ("Support Bot", "Reinstall the GlobalConnect client"),
        ("Customer", "That did not help"),
        ("Support Bot", "Please share the error code"),
    ]:
        cells = table.add_row().cells
        cells[0].text = speaker
        cells[1].text = message
    buffer = io.BytesIO()
    document.save(buffer)

    inspection = inspect_document(name="table.docx", data=buffer.getvalue())

    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.mode == "table"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1
    assert inspection.imported.turn_count == 4


def test_a_scanned_pdf_is_refused_with_a_reason_not_an_empty_conversation() -> None:
    inspection = inspect_document(name="scan.pdf", data=build_pdf([]))

    assert inspection.imported is None
    assert any("no extractable text layer" in warning for warning in inspection.warnings)


def test_pdf_decoding_reports_the_pages_and_the_extracted_text() -> None:
    decoded = decode_document(build_pdf(LINES), name="call.pdf")

    assert decoded.document.pages == 1
    assert decoded.document.lines
    assert decoded.document.text.startswith("Customer: My VPN")


def test_audio_is_a_clear_refusal() -> None:
    with pytest.raises(IngestError, match="audioTranscriptions"):
        decode_document(b"ID3\x03\x00\x00\x00\x00\x00\x00", name="call.mp3")
