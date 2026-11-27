"""Canonical model invariants: a malformed conversation must not be constructible."""

from __future__ import annotations

import pytest

from agentlens.domain.conversation import Conversation, Role, Turn


def test_turn_index_must_be_positive() -> None:
    with pytest.raises(ValueError, match="index must be >= 1"):
        Turn(index=0, role=Role.USER, text="hello")


def test_turn_text_must_not_be_blank() -> None:
    with pytest.raises(ValueError, match="has no text"):
        Turn(index=1, role=Role.USER, text="   ")


def test_tool_turn_requires_a_name() -> None:
    with pytest.raises(ValueError, match="without a tool name"):
        Turn(index=1, role=Role.TOOL, text="{}")


def test_turn_indexes_must_be_contiguous() -> None:
    turns = (
        Turn(index=1, role=Role.USER, text="hello"),
        Turn(index=3, role=Role.ASSISTANT, text="hi"),
    )

    with pytest.raises(ValueError, match="non-contiguous"):
        Conversation(conversation_id="c-1", turns=turns)


def test_conversation_requires_turns_and_id() -> None:
    with pytest.raises(ValueError, match="no turns"):
        Conversation(conversation_id="c-1", turns=())
    with pytest.raises(ValueError, match="conversation_id"):
        Conversation(conversation_id=" ", turns=(Turn(index=1, role=Role.USER, text="hi"),))


def test_role_detection_and_character_count() -> None:
    conversation = Conversation(
        conversation_id="c-1",
        turns=(
            Turn(index=1, role=Role.USER, text="hello"),
            Turn(index=2, role=Role.ASSISTANT, text="hi there"),
        ),
    )

    assert conversation.has_user_and_assistant is True
    assert conversation.character_count == 13
    assert len(conversation.user_turns) == 1
