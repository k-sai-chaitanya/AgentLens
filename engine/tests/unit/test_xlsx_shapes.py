"""Workbook shapes found in real exports: preamble rows, a named transcript sheet, and a cell transcript."""

from __future__ import annotations

import io

from openpyxl import Workbook

from agentlens.ingest.parse import inspect_document, parse_document, parse_with_profile

HEADER = ["Turn", "Time", "Speaker", "Lang", "State", "Content (original)", "English"]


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


def transcript(interaction_id: str) -> list[list[object]]:
    rows: list[list[object]] = [
        ["Transcript 01  |  2026-09-01  09:54:18 IST  |  Interested + Frustrated"],
        ["Interaction ID", interaction_id],
        ["Lead Tag", "Interested"],
        HEADER,
        [1, "00:10", "Bot", "Hindi", "ok", "Namaste", ""],
        [2, "00:20", "Customer", "Hindi", "ok", "Gaadi theek nahi hai", ""],
    ]
    return rows


def test_auto_keeps_the_working_legacy_maruti_adapter() -> None:
    data = workbook_bytes(("T01 Sep1 0954", transcript("20260901/a1")))

    result = parse_document(name="batch.xlsx", data=data, auto=True)

    assert result.conversation_count == 1
    assert result.turn_count == 2
    assert result.profile_id is None


def test_auto_uses_the_transcript_sheet_when_the_first_sheet_is_a_cover() -> None:
    about = [["About this file"], ["Each call is a real customer call."]]
    interactions = [
        ["Call ID", "Interaction ID", "Date", "Turns"],
        ["c-1", "20261013/i-1", "2026-10-13", 2],
        ["c-2", "20261013/i-2", "2026-10-13", 2],
    ]
    transcripts = [["Call ID", "Interaction ID", "Turn", "Speaker", "What was said", "English"]]
    for call in ("c-1", "c-2"):
        transcripts.append([call, f"20261013/{call}", 1, "Bot", f"Hello from {call}", "Hello"])
        transcripts.append([call, f"20261013/{call}", 2, "Customer", f"Hi from {call}", "Hi"])
    data = workbook_bytes(
        ("About", about),
        ("Interactions", interactions),
        ("Transcripts", transcripts),
    )

    generic = parse_with_profile(name="ideal.xlsx", profile="auto", data=data)
    inspection = inspect_document(name="ideal.xlsx", data=data)

    assert generic.conversation_count == 2
    assert generic.turn_count == 4
    assert generic.profile_id == "suggested-table"
    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.table == "Transcripts"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 2


def test_auto_parses_one_row_per_call_with_the_transcript_in_a_cell() -> None:
    rows = [
        ["Daily Report - 14 Oct 2026"],
        ["Call ID", "Date", "Interaction transcript"],
        [
            "c-1",
            "2026-10-14",
            "Bot: Namaste, main Swastik se bol rahi hoon.\n"
            "Customer: Ha, boliye.\n"
            "Bot: Aapko kaun si gaadi chahiye?",
        ],
        [
            "c-2",
            "2026-10-14",
            "Bot: Namaste.\n"
            "Customer: Service ke liye call kiya tha.\n"
            "Bot: Main booking kar deti hoon.",
        ],
    ]
    data = workbook_bytes(("14 Oct", rows))

    generic = parse_with_profile(name="sales.xlsx", profile="auto", data=data)
    inspection = inspect_document(name="sales.xlsx", data=data)

    assert generic.conversation_count == 2
    assert generic.turn_count == 6
    assert generic.profile_id == "suggested-cell"
    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.mode == "cell"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 2


def test_a_one_sided_call_is_rejected_not_scored_as_zero() -> None:
    rows = [
        ["Call ID", "Interaction transcript"],
        ["c-1", "Bot: Namaste.\nBot: Kya main aapki madad kar sakti hoon?"],
        ["c-2", "Bot: Namaste.\nCustomer: Hello."],
    ]
    data = workbook_bytes(("14 Oct", rows))

    result = parse_with_profile(name="one-sided.xlsx", profile="auto", data=data)

    assert result.conversation_count == 1
    assert any("at least one user turn" in item.reason for item in result.rejected)
