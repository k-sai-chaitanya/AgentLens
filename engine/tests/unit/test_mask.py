"""Masking: both renderings, stable ordinals, and no original value left behind."""

from __future__ import annotations

import pytest

from agentlens.domain.conversation import Conversation, Role
from agentlens.ingest.mask import find_spans, luhn_valid, mask, mask_text, verhoeff_valid
from agentlens.ingest.normalize import ParsedTurn, make_conversation


def _conversation(*turns: str) -> Conversation:
    parsed = [
        ParsedTurn(role=Role.USER if index % 2 == 0 else Role.ASSISTANT, text=text)
        for index, text in enumerate(turns)
    ]
    return make_conversation("c-1", parsed, source_ref="test")


def test_email_phone_and_employee_id_are_replaced() -> None:
    text = "Contact Rohan at rohan.mehta@corp.example or +91 98765 43210. Employee EMP-1042."

    display, analysis, counts = mask_text(text)

    assert "[EMAIL_1]" in display
    assert "[PHONE_1]" in display
    assert "[EMPID_1]" in display
    assert "<EMAIL_1>" in analysis
    assert "<PHONE_1>" in analysis
    assert "<EMPID_1>" in analysis
    for raw in ("rohan.mehta@corp.example", "98765", "EMP-1042"):
        assert raw not in display
        assert raw not in analysis
    assert counts["EMAIL"] == 1
    assert counts["PHONE"] == 1
    assert counts["EMPID"] == 1


def test_ordinals_stay_stable_across_turns() -> None:
    conversation = _conversation("Call 9876543210", "Or try 9123456780", "done")

    masked = mask(conversation)

    assert "[PHONE_1]" in masked.turns[0].display_text
    assert "[PHONE_2]" in masked.turns[1].display_text
    assert "<PHONE_1>" in masked.turns[0].analysis_text
    assert "<PHONE_2>" in masked.turns[1].analysis_text
    assert masked.counts["PHONE"] == 2


def test_the_same_value_keeps_the_same_ordinal_across_turns() -> None:
    conversation = _conversation("Call 9876543210", "I will call 9876543210 again", "thanks")

    masked = mask(conversation)

    assert "[PHONE_1]" in masked.turns[0].display_text
    assert "[PHONE_1]" in masked.turns[1].display_text
    assert "<PHONE_1>" in masked.turns[1].analysis_text
    assert masked.counts["PHONE"] == 2


def test_aadhaar_requires_a_valid_checksum() -> None:
    first_eleven = "23456789012"
    valid_digit = next(digit for digit in "0123456789" if verhoeff_valid(first_eleven + digit))
    valid = f"{first_eleven[:4]} {first_eleven[4:8]} {first_eleven[8:]}{valid_digit}"
    invalid_digit = str((int(valid_digit) + 1) % 10)
    invalid = valid[:-1] + invalid_digit

    assert "[AADHAAR_1]" in mask_text(valid)[0]
    assert "AADHAAR" not in mask_text(invalid)[2]


def test_card_requires_luhn() -> None:
    assert luhn_valid("4111111111111111")
    assert not luhn_valid("4111111111111112")
    assert "[CARD_1]" in mask_text("card 4111 1111 1111 1111 expires soon")[0]


def test_dates_times_and_short_numbers_are_left_alone() -> None:
    text = "Raised on 2026-11-03 at 09:40, ticket R-0042, 500 conversations, turn 12."

    display, analysis, counts = mask_text(text)

    assert counts == {}
    assert display == text
    assert analysis == text


def test_spans_do_not_overlap() -> None:
    spans = find_spans("mail a@b.com then call +91 98765 43210")

    assert len(spans) == 2
    assert spans[0].end <= spans[1].start


@pytest.mark.parametrize(("digits", "expected"), [("2363", True), ("2364", False)])
def test_verhoeff_known_vectors(digits: str, expected: bool) -> None:
    assert verhoeff_valid(digits) is expected


def test_mask_keeps_roles_and_source() -> None:
    masked = mask(_conversation("hello", "hi there"))

    assert masked.conversation_id == "c-1"
    assert masked.source_ref == "test"
    assert [turn.role for turn in masked.turns] == ["user", "assistant"]
    assert masked.entity_count == 0
