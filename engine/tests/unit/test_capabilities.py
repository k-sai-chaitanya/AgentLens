"""Capability derivation: every flag reads real source data; absent data stays absent."""

from __future__ import annotations

from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.domain.conversation import Conversation, Role, Turn
from agentlens.pipeline.router import Capabilities, Status, route


def _turns(
    context: str | None = None,
    latency: int | None = None,
    tokens: int | None = None,
) -> tuple[Turn, ...]:
    return (
        Turn(index=1, role=Role.USER, text="How long is the powertrain warranty for this car?"),
        Turn(
            index=2,
            role=Role.ASSISTANT,
            text="The powertrain is covered for five years or one hundred thousand kilometres.",
            retrieved_context=context,
            latency_ms=latency,
            tokens=tokens,
        ),
    )


def _conversation(**kwargs) -> Conversation:
    return Conversation(conversation_id="c-1", turns=_turns(**kwargs))


def test_absent_fields_stay_absent() -> None:
    capabilities = Capabilities.from_conversations([_conversation()])

    assert capabilities.retrieved_context is False
    assert capabilities.latency is False
    assert capabilities.tokens is False
    assert capabilities.user_feedback is False
    assert capabilities.reference is False
    assert capabilities.session_timestamps is False
    assert capabilities.tool_trace is False


def test_retrieved_context_is_derived_from_turns() -> None:
    conversation = _conversation(context="Policy manual: the powertrain is covered for five years.")

    capabilities = Capabilities.from_conversations([conversation])

    assert capabilities.retrieved_context is True


def test_latency_and_tokens_are_derived_from_turns() -> None:
    conversation = _conversation(latency=420, tokens=310)

    capabilities = Capabilities.from_conversations([conversation])

    assert capabilities.latency is True
    assert capabilities.tokens is True


def test_feedback_reference_and_timestamps_are_derived_from_the_conversation() -> None:
    conversation = Conversation(
        conversation_id="c-1",
        turns=_turns(),
        feedback="resolved to my satisfaction",
        reference_answer="Five years or one hundred thousand kilometres, whichever comes first.",
        started_at="2026-01-05T09:00:00+00:00",
    )

    capabilities = Capabilities.from_conversations([conversation])

    assert capabilities.user_feedback is True
    assert capabilities.reference is True
    assert capabilities.session_timestamps is True


def test_one_conversation_is_enough_for_the_batch_capability() -> None:
    plain = _conversation()
    grounded = _conversation(context="The warranty page states five years of coverage.")

    capabilities = Capabilities.from_conversations([plain, grounded])

    assert capabilities.retrieved_context is True


def test_rq04_follows_the_presence_of_context() -> None:
    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    baseline = load_baseline(catalogue)

    without = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations([_conversation()]),
    )
    decision = next(item for item in without.decisions if item.metric_id == "RQ-04")
    assert decision.status is Status.NOT_ASSESSABLE
    assert decision.reason == "no retrieved context in source"

    grounded = _conversation(context="The warranty page states five years of coverage.")
    with_context = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations([grounded]),
    )
    decision = next(item for item in with_context.decisions if item.metric_id == "RQ-04")
    assert decision.status is Status.APPLICABLE
    assert "grounding" in with_context.judge_families
