"""The fake judge is deterministic, honest about itself, and cites text that verifies."""

from __future__ import annotations

from agentlens.domain.config import load_catalogue
from agentlens.domain.conversation import Role
from agentlens.domain.evidence import all_verified, verify_citations
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.ingest.normalize import ParsedTurn, make_conversation
from agentlens.judges.fake import (
    PLACEHOLDER_CONFIDENCE,
    PLACEHOLDER_RATIONALE,
    PLACEHOLDER_SCORE,
    FakeJudge,
)


def _masked(*, with_assistant: bool = True) -> MaskedConversation:
    turns = [ParsedTurn(role=Role.USER, text="I cannot log in and need access today.")]
    if with_assistant:
        turns.append(
            ParsedTurn(
                role=Role.ASSISTANT,
                text="Please contact the service desk and ask for an account reset.",
            )
        )
    return mask(make_conversation("c-1", turns, source_ref="test"))


def _judge() -> FakeJudge:
    catalogue = load_catalogue()
    return FakeJudge(
        family="outcome",
        metrics=[catalogue.require("BO-01"), catalogue.require("BO-06")],
    )


def test_one_placeholder_finding_per_metric() -> None:
    findings = _judge().evaluate(_masked())

    assert [finding.metric_id for finding in findings] == ["BO-01", "BO-06"]
    assert {finding.raw for finding in findings} == {PLACEHOLDER_SCORE}
    assert {finding.confidence for finding in findings} == {PLACEHOLDER_CONFIDENCE}
    assert {finding.rationale for finding in findings} == {PLACEHOLDER_RATIONALE}
    assert "not an assessment" in findings[0].rationale


def test_findings_are_stable_between_calls() -> None:
    assert _judge().evaluate(_masked()) == _judge().evaluate(_masked())


def test_citation_verifies_against_the_conversation() -> None:
    masked = _masked()
    findings = _judge().evaluate(masked)

    verified = verify_citations(masked, findings[0].citations)

    assert verified[0].verified is True
    assert all_verified(verified) is True
    assert verified[0].turn == 2


def test_conversation_without_an_assistant_turn_has_no_citation() -> None:
    findings = _judge().evaluate(_masked(with_assistant=False))

    assert findings[0].citations == ()
    assert findings[0].raw == PLACEHOLDER_SCORE
