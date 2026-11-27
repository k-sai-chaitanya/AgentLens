"""Evidence verification: a finding must cite a real turn, with text that can carry the claim."""

from __future__ import annotations

from agentlens.domain.conversation import Role
from agentlens.domain.evidence import Citation, all_verified, verify_citations
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.ingest.normalize import ParsedTurn, make_conversation


def _masked() -> MaskedConversation:
    conversation = make_conversation(
        "c-1",
        [
            ParsedTurn(role=Role.USER, text="I cannot reach the VPN from home."),
            ParsedTurn(
                role=Role.ASSISTANT,
                text="I will call 9876543210 after 5pm and confirm the VPN fix.",
            ),
            ParsedTurn(role=Role.USER, text="Thanks, that works."),
        ],
        source_ref="test",
    )
    return mask(conversation)


def test_quote_from_the_cited_turn_verifies() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=2, quote="call [PHONE_1] after 5pm")])

    assert result[0].verified is True
    assert result[0].reason == "ok"
    assert result[0].view == "display"


def test_analysis_placeholder_verifies_against_the_rendering() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=2, quote="call <PHONE_1> after 5pm")])

    assert result[0].verified is True
    assert result[0].view == "analysis"


def test_quote_from_the_wrong_turn_fails() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=1, quote="call [PHONE_1] after 5pm")])

    assert result[0].verified is False
    assert result[0].reason == "quote does not appear in turn 1"


def test_nonexistent_turn_fails() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=99, quote="something from turn ninety-nine")])

    assert result[0].verified is False
    assert result[0].reason == "turn 99 does not exist"


def test_short_quote_fails_even_when_present() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=3, quote="works")])

    assert result[0].verified is False
    assert "shorter than 10 characters" in result[0].reason


def test_bare_acknowledgement_fails_even_when_long_enough() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=3, quote="Thank you!")])

    assert result[0].verified is False
    assert result[0].reason == "quote is a bare acknowledgement"


def test_single_word_quote_fails() -> None:
    masked = _masked()

    result = verify_citations(masked, [Citation(turn=3, quote="Thanks,works")])

    assert result[0].verified is False
    assert result[0].reason == "quote is a single word"


def test_all_verified_requires_at_least_one_citation() -> None:
    masked = _masked()
    good = verify_citations(masked, [Citation(turn=2, quote="call [PHONE_1] after 5pm")])
    bad = verify_citations(masked, [Citation(turn=2, quote="not in the transcript at all")])

    assert all_verified(good) is True
    assert all_verified(bad) is False
    assert all_verified(()) is False
