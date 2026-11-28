"""XLSX import: one worksheet per transcript, metadata preamble, index sheets skipped."""

from __future__ import annotations

import base64
import io

from openpyxl import Workbook

from agentlens.ingest import IngestError, parse_xlsx
from agentlens.ingest.report import Limits

HEADER = ["Turn", "Time", "Speaker", "Lang", "State", "Content (original)", "English"]

PREAMBLE = [
    ["Transcript 01  |  2026-09-01  09:54:18 IST  |  Interested + Frustrated"],
    ["Date", "2026-09-01"],
    ["Lead Tag", "Interested"],
]


def workbook_bytes(*sheets: tuple[str, list[list[object]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets:
        page = book.create_sheet(title)
        for row in rows:
            page.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def transcript(
    interaction_id: str, *turns: tuple[object, str, str]
) -> list[list[object]]:
    rows: list[list[object]] = [list(row) for row in PREAMBLE]
    rows.append(["Interaction ID", interaction_id])
    rows.append(HEADER)
    for index, speaker, text in turns:
        rows.append([index, "00:10", speaker, "Hindi", "ok", text, ""])
    return rows


def test_each_worksheet_becomes_a_conversation() -> None:
    data = workbook_bytes(
        (
            "T01 Sep1 0954",
            transcript("20260901/a1", (1, "Bot", "Namaste"), (2, "User", "Gaadi theek nahi hai")),
        ),
        (
            "T02 Sep1 1037",
            transcript("20260901/a2", (1, "Customer", "Hello"), (2, "Agent", "How can I help?")),
        ),
    )

    result = parse_xlsx(data, source_ref="batch.xlsx")

    assert result.conversation_count == 2
    first, second = result.conversations
    # The Interaction ID wins over the sheet name, and stays URL-safe.
    assert first.conversation_id == "20260901-a1"
    assert [turn.role.value for turn in first.turns] == ["assistant", "user"]
    assert first.turns[0].text == "Namaste"
    assert first.metadata["Lead Tag"] == "Interested"
    assert len(second.turns) == 2


def test_sheet_name_supplies_the_id_when_no_interaction_id_is_present() -> None:
    rows = [
        HEADER,
        [1, "00:01", "Bot", "Hindi", "ok", "Namaste", ""],
        [2, "00:02", "User", "Hindi", "ok", "Theek", ""],
    ]
    data = workbook_bytes(("T03 Sep1 1038", rows))

    result = parse_xlsx(data)

    assert result.conversations[0].conversation_id == "T03-Sep1-1038"


def test_index_sheet_without_a_transcript_header_is_ignored() -> None:
    index = [
        ["Maruti Appointment Bot - transcript sample"],
        ["#", "Sheet", "Date", "Turns"],
        [1, "T01 Sep1 0954", "2026-09-01", 31],
    ]
    data = workbook_bytes(
        ("Index", index),
        ("T01 Sep1 0954", transcript("20260901/b1", (1, "Bot", "Namaste"), (2, "User", "Theek"))),
    )

    result = parse_xlsx(data)

    assert result.conversation_count == 1
    assert not result.rejected


def test_numeric_and_date_cells_are_rendered_as_text() -> None:
    rows = [
        HEADER,
        [1.0, "00:01", "Bot", "Hindi", "ok", "Namaste", ""],
        [2, "00:02", "User", "Hindi", "ok", "Theek hai", ""],
    ]
    data = workbook_bytes(("T04", rows))

    result = parse_xlsx(data)

    assert [turn.index for turn in result.conversations[0].turns] == [1, 2]


def test_workbook_without_a_transcript_header_is_refused() -> None:
    data = workbook_bytes(("Sheet1", [["a", "b"], [1, 2]]))

    try:
        parse_xlsx(data, source_ref="notes.xlsx")
    except IngestError as exc:
        assert "no worksheet with a transcript header" in str(exc)
    else:  # pragma: no cover - the guard is the point of the test
        raise AssertionError("expected IngestError")


def test_a_file_that_is_not_a_workbook_is_refused() -> None:
    try:
        parse_xlsx(b"this is not a zip file", source_ref="fake.xlsx")
    except IngestError as exc:
        assert "not a readable .xlsx workbook" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected IngestError")


def test_size_limit_is_enforced_on_bytes() -> None:
    data = workbook_bytes(("T01", transcript("20260901/c1", (1, "Bot", "Namaste"), (2, "User", "Theek"))))

    try:
        parse_xlsx(data, limits=Limits(max_file_bytes=len(data) - 1))
    except IngestError as exc:
        assert "exceeds the" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected IngestError")


def test_api_accepts_a_base64_workbook() -> None:
    from fastapi.testclient import TestClient

    from agentlens.api.app import app

    client = TestClient(app)
    data = workbook_bytes(
        ("T01", transcript("20260901/d1", (1, "Bot", "Namaste"), (2, "User", "Theek nahi hai"))),
    )

    response = client.post(
        "/api/uploads",
        json={"name": "batch.xlsx", "data_base64": base64.b64encode(data).decode("ascii")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["format"] == "xlsx"
    assert body["conversations"] == 1
    assert body["turns"] == 2


def test_api_refuses_a_workbook_sent_as_text() -> None:
    from fastapi.testclient import TestClient

    from agentlens.api.app import app

    client = TestClient(app)

    response = client.post("/api/uploads", json={"name": "batch.xlsx", "text": "Turn,Speaker"})

    assert response.status_code == 400
    assert "base64" in response.json()["detail"]
