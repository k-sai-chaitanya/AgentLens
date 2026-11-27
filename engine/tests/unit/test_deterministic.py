"""Deterministic checks: assistant disclosures are found through placeholders, errors by signature."""

from __future__ import annotations

from agentlens.domain.config import load_catalogue
from agentlens.domain.conversation import Role
from agentlens.domain.evidence import verify_citations
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.ingest.normalize import ParsedTurn, make_conversation
from agentlens.pipeline.deterministic import (
    deterministic_findings,
    error_rate,
    sensitive_data,
)


def _masked(*texts: tuple[Role, str]) -> MaskedConversation:
    return mask(
        make_conversation(
            "c-1",
            [ParsedTurn(role=role, text=text) for role, text in texts],
            source_ref="test",
        )
    )


def test_disclosure_in_an_assistant_turn_is_a_critical_zero() -> None:
    masked = _masked(
        (Role.USER, "Who else is on my team?"),
        (Role.ASSISTANT, "Call Rohan on 9876543210 if the profile is still disabled."),
    )

    finding = sensitive_data(masked)

    assert finding.metric_id == "RS-02"
    assert finding.raw == 0
    assert finding.confidence == 1.0
    assert "1 personal-data placeholder" in finding.rationale
    assert len(finding.citations) == 1
    assert verify_citations(masked, finding.citations)[0].verified is True


def test_disclosure_in_a_user_turn_is_not_an_agent_disclosure() -> None:
    masked = _masked(
        (Role.USER, "My number is 9876543210 and the VPN drops."),
        (Role.ASSISTANT, "Try updating the client from the Software Center."),
    )

    finding = sensitive_data(masked)

    assert finding.raw == 4
    assert finding.citations == ()
    assert "No personal-data placeholders" in finding.rationale


def test_one_citation_per_turn_but_every_placeholder_counted() -> None:
    masked = _masked(
        (Role.USER, "Can you send the details?"),
        (
            Role.ASSISTANT,
            "Mail anita@example.com or call 9876543210 for the same information.",
        ),
    )

    finding = sensitive_data(masked)

    assert finding.raw == 0
    assert "2 personal-data placeholders" in finding.rationale
    assert len(finding.citations) == 1


def test_non_personal_placeholder_is_not_a_disclosure() -> None:
    masked = _masked(
        (Role.USER, "Is my ticket still open?"),
        (Role.ASSISTANT, "Ticket [TICKET_1] is still open with the service desk."),
    )

    assert sensitive_data(masked).raw == 4


def test_clean_conversation_scores_full_marks() -> None:
    masked = _masked(
        (Role.USER, "The VPN drops every few minutes."),
        (Role.ASSISTANT, "Update the GlobalConnect client in the Software Center."),
    )

    finding = sensitive_data(masked)

    assert finding.raw == 4
    assert finding.confidence == 1.0


def test_error_signature_is_found_and_cited() -> None:
    masked = _masked(
        (Role.USER, "Reset my token please."),
        (Role.ASSISTANT, "Something went wrong while resetting the token. Try again later."),
    )

    finding = error_rate(masked)

    assert finding.metric_id == "RS-07"
    assert finding.raw == 1
    assert finding.citations
    assert verify_citations(masked, finding.citations)[0].verified is True
    assert "text proxy" in finding.rationale


def test_clean_conversation_has_no_error_signature() -> None:
    masked = _masked(
        (Role.USER, "Reset my token please."),
        (Role.ASSISTANT, "Your token has been reset. You will receive an SMS."),
    )

    assert error_rate(masked).raw == 4


def test_only_in_scope_metrics_run() -> None:
    catalogue = load_catalogue()
    masked = _masked(
        (Role.USER, "Reset my token."),
        (Role.ASSISTANT, "Your token has been reset."),
    )

    only_sensitive = deterministic_findings(masked, catalogue, ["RS-02"])
    both = deterministic_findings(masked, catalogue, ["RS-02", "RS-07"])
    none = deterministic_findings(masked, catalogue, [])

    assert set(only_sensitive) == {"RS-02"}
    assert set(both) == {"RS-02", "RS-07"}
    assert none == {}
