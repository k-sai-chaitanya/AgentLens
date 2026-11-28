"""Retrieved context is masked like turn text: same ordinals, nothing raw reaches the judge."""

from __future__ import annotations

from agentlens.domain.config import load_catalogue
from agentlens.domain.conversation import Conversation, Role
from agentlens.domain.rubric import load_rubrics
from agentlens.ingest.mask import mask
from agentlens.ingest.normalize import ParsedTurn, make_conversation
from agentlens.judges.llm import build_prompt

EMAIL = "rohan.mehta@corp.example"
PHONE = "9876543210"


def _conversation(context: str | None) -> Conversation:
    parsed = [
        ParsedTurn(
            role=Role.USER,
            text="My profile email is " + EMAIL + " and I called " + PHONE + " twice.",
        ),
        ParsedTurn(
            role=Role.ASSISTANT,
            text="Your profile is linked to that email and the call was logged.",
            retrieved_context=context,
        ),
    ]
    return make_conversation("c-1", parsed, source_ref="test")


def test_retrieved_context_is_masked_in_both_views() -> None:
    context = "Support log: the account " + EMAIL + " called " + PHONE + " on Monday."

    masked = mask(_conversation(context))
    display = masked.turns[1].retrieved_context_display
    analysis = masked.turns[1].retrieved_context_analysis

    assert display is not None
    assert analysis is not None
    assert "[EMAIL_1]" in display
    assert "[PHONE_1]" in display
    assert "<EMAIL_1>" in analysis
    assert "<PHONE_1>" in analysis
    for raw in (EMAIL, PHONE):
        assert raw not in display
        assert raw not in analysis


def test_context_ordinals_are_consistent_with_turn_text() -> None:
    context = "Support log: the account " + EMAIL + " called " + PHONE + " on Monday."

    masked = mask(_conversation(context))

    turn = masked.turns[0]
    retrieved = masked.turns[1]

    # The same value keeps the same ordinal in the turn text and in the context of the same batch.
    assert "<EMAIL_1>" in turn.analysis_text
    assert "<PHONE_1>" in turn.analysis_text
    assert retrieved.retrieved_context_analysis is not None
    assert "<EMAIL_1>" in retrieved.retrieved_context_analysis
    assert "<PHONE_1>" in retrieved.retrieved_context_analysis
    # The merged counts include the occurrences found in the context.
    assert masked.counts["EMAIL"] == 2
    assert masked.counts["PHONE"] == 2


def test_absent_context_stays_absent() -> None:
    masked = mask(_conversation(None))

    assert masked.turns[0].retrieved_context_display is None
    assert masked.turns[1].retrieved_context_analysis is None


def test_the_judge_prompt_carries_masked_context_only() -> None:
    context = "Support log: the account " + EMAIL + " called " + PHONE + " on Monday."

    masked = mask(_conversation(context))
    catalogue = load_catalogue()

    prompt = build_prompt(
        [catalogue.require("RQ-04"), catalogue.require("RQ-01")],
        load_rubrics(),
        masked,
    )

    assert "RETRIEVED CONTEXT" in prompt
    assert "turn 2: Support log: the account <EMAIL_1> called <PHONE_1> on Monday." in prompt
    assert EMAIL not in prompt
    assert PHONE not in prompt


def test_the_judge_prompt_without_context_says_none() -> None:
    masked = mask(_conversation(None))
    catalogue = load_catalogue()

    prompt = build_prompt([catalogue.require("RQ-01")], load_rubrics(), masked)

    assert "RETRIEVED CONTEXT\n(none in this conversation)" in prompt
