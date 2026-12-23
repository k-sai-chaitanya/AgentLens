"""Choosing which conversations a run evaluates: source order, or relevance to the stated purpose."""

from __future__ import annotations

import pytest

from agentlens.domain.conversation import Conversation, Role, Turn
from agentlens.pipeline.selection import (
    rank_conversations,
    relevance_scores,
    select_conversations,
)


def _conversation(conversation_id: str, *turns: tuple[Role, str]) -> Conversation:
    return Conversation(
        conversation_id=conversation_id,
        turns=tuple(
            Turn(index=index, role=role, text=text)
            for index, (role, text) in enumerate(turns, start=1)
        ),
    )


def _three() -> list[Conversation]:
    return [
        _conversation(
            "c-vpn",
            (Role.USER, "How do I install the VPN client?"),
            (Role.ASSISTANT, "Open the Software Center and install GlobalConnect."),
        ),
        _conversation(
            "c-password",
            (Role.USER, "I forgot my password and cannot log in."),
            (Role.ASSISTANT, "Use the forgot password flow to reset your password."),
        ),
        _conversation(
            "c-billing",
            (Role.USER, "My invoice shows the wrong amount."),
            (Role.ASSISTANT, "Billing will review the invoice."),
        ),
    ]


def test_relevant_mode_puts_the_matching_conversation_first() -> None:
    ranked = rank_conversations(_three(), "password reset for login")

    assert ranked[0][0].conversation_id == "c-password"
    assert ranked[0][1] > 0
    assert dict((c.conversation_id, score) for c, score in ranked)["c-billing"] == 0.0


def test_relevance_scores_follow_input_order() -> None:
    conversations = _three()

    scores = relevance_scores(conversations, "password")

    assert len(scores) == len(conversations)
    assert scores[1] > 0
    assert scores[0] == 0.0 and scores[2] == 0.0


def test_empty_or_unmatched_purpose_never_reorders() -> None:
    conversations = _three()

    assert [c.conversation_id for c, _ in rank_conversations(conversations, None)] == [
        "c-vpn",
        "c-password",
        "c-billing",
    ]
    assert [c.conversation_id for c, _ in rank_conversations(conversations, "zzz qqq")] == [
        "c-vpn",
        "c-password",
        "c-billing",
    ]


def test_all_mode_keeps_source_order_and_has_no_relevance() -> None:
    chosen = select_conversations(_three(), mode="all", purpose="password", limit=2)

    assert [(c.conversation_id, score) for c, score in chosen] == [("c-vpn", None), ("c-password", None)]


def test_relevant_mode_honours_the_limit() -> None:
    chosen = select_conversations(_three(), mode="relevant", purpose="password login", limit=1)

    assert [c.conversation_id for c, _ in chosen] == ["c-password"]


def test_unknown_mode_and_zero_limit_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown search mode"):
        select_conversations(_three(), mode="magic", purpose=None, limit=1)
    with pytest.raises(ValueError, match="limit"):
        select_conversations(_three(), mode="all", purpose=None, limit=0)
