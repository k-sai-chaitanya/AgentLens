"""Text import: separators, speaker labels, continuation lines and the documented limits."""

from __future__ import annotations

import pytest

from agentlens.domain.conversation import Role
from agentlens.ingest import IngestError, Limits, parse_text
from tests.unit.sample_data import SAMPLE_PASTE


def test_sample_paste_yields_two_conversations() -> None:
    result = parse_text(SAMPLE_PASTE, source_ref="paste")

    assert result.conversation_count == 2
    assert result.turn_count == 10
    assert result.rejected == ()
    first, second = result.conversations
    assert first.conversation_id == "paste#1"
    assert second.conversation_id == "paste#2"
    assert first.turns[0].role is Role.USER
    assert first.turns[0].index == 1
    assert [turn.index for turn in first.turns] == [1, 2, 3, 4, 5, 6]


def test_speaker_aliases_and_tool_turns() -> None:
    text = """Customer: where is my order?
Bot: checking
Tool[order_lookup]: {"id": "A1"}
Agent: it ships today.
Human: thanks"""
    result = parse_text(text)

    roles = [turn.role for turn in result.conversations[0].turns]
    assert roles == [Role.USER, Role.ASSISTANT, Role.TOOL, Role.ASSISTANT, Role.USER]
    assert result.conversations[0].turns[2].tool_name == "order_lookup"


def test_unknown_prefix_continues_the_previous_message() -> None:
    text = """User: My VPN drops.
Note: only on Wi-Fi.
Assistant: Try disabling Wi-Fi power saving."""

    result = parse_text(text)
    turns = result.conversations[0].turns

    assert len(turns) == 2
    assert turns[0].text == "My VPN drops.\nNote: only on Wi-Fi."


def test_text_before_first_speaker_is_rejected() -> None:
    text = """Some exported header nonsense
User: hello
Assistant: hi"""

    result = parse_text(text)

    assert result.conversation_count == 0
    assert len(result.rejected) == 1
    assert "text before the first speaker" in result.rejected[0].reason


def test_conversation_without_an_assistant_turn_is_rejected() -> None:
    result = parse_text("User: hello\nUser: are you there?")

    assert result.conversation_count == 0
    assert "at least one user turn and one assistant turn" in result.rejected[0].reason


def test_duplicate_content_is_rejected_with_a_reason() -> None:
    text = f"{SAMPLE_PASTE}\n---\n{SAMPLE_PASTE}"
    result = parse_text(text)

    assert result.conversation_count == 2
    assert any("duplicate" in rejection.reason for rejection in result.rejected)


def test_turn_limit_is_enforced() -> None:
    lines = []
    for index in range(101):
        lines.append(f"User: question {index}")
        lines.append(f"Assistant: answer {index}")
    result = parse_text("\n".join(lines), limits=Limits(max_turns=200))

    assert result.conversation_count == 0
    assert "exceeds the 200-turn limit" in result.rejected[0].reason


def test_message_limit_is_enforced() -> None:
    text = f"User: {'x' * 20_001}\nAssistant: ok"

    result = parse_text(text)

    assert result.conversation_count == 0
    assert "exceeds 20,000 characters" in result.rejected[0].reason


def test_empty_input_is_a_file_level_error() -> None:
    with pytest.raises(IngestError, match="empty"):
        parse_text("   \n  ")


def test_oversized_input_is_a_file_level_error() -> None:
    with pytest.raises(IngestError, match="MB limit"):
        parse_text("User: hi\nAssistant: hello", limits=Limits(max_file_bytes=5))


def test_invalid_ratio_blocks_the_import() -> None:
    text = "\n---\n".join(["User: only one side"] * 5 + [SAMPLE_PASTE])
    result = parse_text(text)

    assert result.invalid_ratio > 0.2
    assert result.blocked is True
