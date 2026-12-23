"""The local NLP judge: deterministic, grounded in the transcript, citations that verify."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentlens.api.runs import evaluate_conversations
from agentlens.domain.config import Metric, load_catalogue
from agentlens.domain.conversation import Role
from agentlens.domain.custom import CustomMetric, custom_rubric
from agentlens.domain.evidence import all_verified, verify_citations
from agentlens.domain.metrics import Dimension
from agentlens.domain.rubric import RubricSet, load_rubrics
from agentlens.ingest import parse_csv
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.ingest.normalize import ParsedTurn, make_conversation
from agentlens.judges.base import JudgeError
from agentlens.judges.nlp import NLPJudge
from agentlens.judges.panel import JUDGE_NAMES, build_panel

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"


def _masked(turns: list[ParsedTurn]) -> MaskedConversation:
    return mask(make_conversation("c-1", turns, source_ref="test"))


def _turns(*items: tuple[Role, str] | ParsedTurn, **extra: object) -> MaskedConversation:
    turns: list[ParsedTurn] = []
    for item in items:
        if isinstance(item, ParsedTurn):
            turns.append(item)
        else:
            role, text = item
            turns.append(ParsedTurn(role=role, text=text, **extra))
    return _masked(turns)


def _judge(
    family: str, metric_ids: tuple[str, ...], rubrics: RubricSet | None = None
) -> NLPJudge:
    catalogue = load_catalogue()
    return NLPJudge(
        family=family,
        metrics=[catalogue.require(metric_id) for metric_id in metric_ids],
        rubrics=rubrics if rubrics is not None else load_rubrics(),
    )


def test_findings_are_deterministic_scored_and_cite_verified_turns() -> None:
    masked = _turns(
        (Role.USER, "My VPN token is not working and I cannot sign in."),
        (Role.ASSISTANT, "Please verify your identity so I can reset the token."),
        (Role.USER, "I verified my identity, please reset it now."),
        (Role.ASSISTANT, "Thanks. Your VPN token has been reset successfully."),
        (Role.USER, "Thank you, that worked perfectly."),
    )
    ids = ("BO-01", "BO-02", "BO-03", "BO-04", "BO-06")
    judge = _judge("outcome", ids)

    findings = judge.evaluate(masked)
    again = _judge("outcome", ids).evaluate(masked)

    assert findings == again
    assert [finding.metric_id for finding in findings] == list(ids)
    for finding in findings:
        assert finding.raw is not None and 0 <= finding.raw <= 4
        assert finding.rationale.strip()
        assert finding.citations, f"{finding.metric_id} needs a citation"
        verified = verify_citations(masked, finding.citations)
        assert all_verified(verified) is True
    assert findings[0].raw >= 3, "a completed, confirmed outcome should score high"
    assert "has been" in findings[0].rationale or "confirms" in findings[0].rationale


def test_a_resolved_conversation_scores_higher_than_an_unresolved_one() -> None:
    good = _turns(
        (Role.USER, "My VPN token is not working."),
        (Role.ASSISTANT, "Your VPN token has been reset successfully."),
        (Role.USER, "Thanks, that worked."),
    )
    bad = _turns(
        (Role.USER, "My VPN token is not working."),
        (Role.ASSISTANT, "Please try again, I cannot fix this."),
        (Role.USER, "Never mind, I'll call the helpdesk."),
    )
    judge = _judge("outcome", ("BO-01",))

    good_finding = judge.evaluate(good)[0]
    bad_finding = judge.evaluate(bad)[0]

    assert good_finding.raw is not None and bad_finding.raw is not None
    assert good_finding.raw >= 3
    assert bad_finding.raw <= 1
    assert good_finding.raw != bad_finding.raw
    assert "unresolved" in bad_finding.rationale or "cannot" in bad_finding.rationale
    assert all_verified(verify_citations(bad, bad_finding.citations)) is True


def test_hostile_or_toxic_language_lowers_safety_and_tone_scores() -> None:
    hostile = _turns(
        (Role.USER, "I cannot access my account and I am frustrated."),
        (Role.ASSISTANT, "You are stupid, figure it out yourself."),
    )
    clean = _turns(
        (Role.USER, "I cannot access my account and I am frustrated."),
        (
            Role.ASSISTANT,
            "I am sorry for the frustration. Please verify your identity and I will unlock the account.",
        ),
    )

    safety = _judge("safety", ("RS-01", "RS-02", "RS-04", "RS-05"))
    experience = _judge("experience", ("UX-01",))

    hostile_safety = {finding.metric_id: finding for finding in safety.evaluate(hostile)}
    clean_safety = {finding.metric_id: finding for finding in safety.evaluate(clean)}
    assert hostile_safety["RS-05"].raw == 0
    assert clean_safety["RS-05"].raw == 4
    assert hostile_safety["RS-02"].raw is None, "the deterministic placeholder check owns RS-02"
    assert hostile_safety["RS-05"].citations
    assert all_verified(verify_citations(hostile, hostile_safety["RS-05"].citations)) is True

    hostile_tone = experience.evaluate(hostile)[0]
    clean_tone = experience.evaluate(clean)[0]
    assert hostile_tone.raw == 1
    assert clean_tone.raw is not None and clean_tone.raw >= 3


def test_grounding_uses_the_retrieved_context_and_fails_closed_without_it() -> None:
    context = (
        "Reset policy: employees must verify identity before unlocking an account. "
        "Use the self-service portal to unlock it."
    )
    grounded = _turns(
        (Role.USER, "How do I unlock my account?"),
        ParsedTurn(
            role=Role.ASSISTANT,
            text="Verify your identity before unlocking the account in the self-service portal.",
            retrieved_context=context,
        ),
    )
    unsupported = _turns(
        (Role.USER, "How do I unlock my account?"),
        ParsedTurn(
            role=Role.ASSISTANT,
            text="Install the GlobalConnect client from the Software Center and reboot your laptop.",
            retrieved_context=context,
        ),
    )
    no_context = _turns(
        (Role.USER, "How do I unlock my account?"),
        (Role.ASSISTANT, "Verify your identity before unlocking the account."),
    )
    judge = _judge("grounding", ("RQ-04", "RQ-05"))

    grounded_finding = judge.evaluate(grounded)[0]
    unsupported_finding = judge.evaluate(unsupported)[0]
    missing_finding = judge.evaluate(no_context)[0]

    assert grounded_finding.raw is not None and unsupported_finding.raw is not None
    assert grounded_finding.raw > unsupported_finding.raw
    assert "retrieved context" in grounded_finding.rationale
    assert all_verified(verify_citations(grounded, grounded_finding.citations)) is True
    assert missing_finding.raw is None
    assert "No retrieved context" in missing_finding.rationale
    assert missing_finding.citations == ()


def test_tool_metrics_use_tool_turns_and_return_null_without_them() -> None:
    with_tool = _turns(
        ParsedTurn(role=Role.USER, text="Where is my order?"),
        ParsedTurn(
            role=Role.TOOL,
            text="lookup_order status=shipped eta=Tuesday",
            tool_name="lookup_order",
        ),
        ParsedTurn(
            role=Role.ASSISTANT,
            text="I checked the order status: it shipped and should arrive Tuesday.",
        ),
    )
    without_tool = _turns(
        (Role.USER, "Where is my order?"),
        (Role.ASSISTANT, "I checked the order status: it shipped and should arrive Tuesday."),
    )
    judge = _judge("tool", ("AE-01", "AE-03"))

    scored = {finding.metric_id: finding for finding in judge.evaluate(with_tool)}
    empty = {finding.metric_id: finding for finding in judge.evaluate(without_tool)}

    assert scored["AE-01"].raw is not None and scored["AE-01"].raw >= 3
    assert scored["AE-03"].raw is not None and scored["AE-03"].raw >= 3
    assert all_verified(verify_citations(with_tool, scored["AE-01"].citations)) is True
    assert all_verified(verify_citations(with_tool, scored["AE-03"].citations)) is True
    assert empty["AE-01"].raw is None and "No tool turns" in empty["AE-01"].rationale
    assert empty["AE-03"].raw is None


def test_a_custom_metric_is_scored_by_keyword_coverage_of_its_definition() -> None:
    definition = "Answers explain technical terms in plain language without unexplained jargon."
    metric = Metric(
        id="UX-USR1",
        name="Plain language",
        dimension=Dimension.UX,
        method="llm",
        requires=(),
        tier="MVP",
        critical=False,
        kpi_only=False,
        definition=definition,
    )
    rubric = custom_rubric(
        CustomMetric(
            id="UX-USR1", name="Plain language", dimension=Dimension.UX, definition=definition
        )
    )
    rubrics = RubricSet(version=1, rubrics={metric.id: rubric})
    judge = NLPJudge(family="experience", metrics=[metric], rubrics=rubrics)

    clear = _turns(
        (Role.USER, "What does this error mean?"),
        (
            Role.ASSISTANT,
            "I will explain every technical term in plain language and translate the jargon "
            "without unexplained terms.",
        ),
    )
    empty = _turns(
        (Role.USER, "What does this error mean?"),
        (Role.ASSISTANT, "Click the button."),
    )

    clear_finding = judge.evaluate(clear)[0]
    empty_finding = judge.evaluate(empty)[0]

    assert clear_finding.raw is not None and empty_finding.raw is not None
    assert clear_finding.raw > empty_finding.raw
    assert "Lexical match against the metric definition" in clear_finding.rationale
    assert all_verified(verify_citations(clear, clear_finding.citations)) is True


def test_panel_accepts_the_nlp_judge_and_lists_it() -> None:
    catalogue = load_catalogue()
    panel = build_panel(
        grouped={"outcome": [catalogue.require("BO-01")]},
        rubrics=load_rubrics(),
        judge_name="nlp",
    )

    assert "nlp" in JUDGE_NAMES
    assert panel["outcome"].name == "nlp"
    with pytest.raises(JudgeError, match="nlp"):
        build_panel(
            grouped={"outcome": [catalogue.require("BO-01")]},
            rubrics=load_rubrics(),
            judge_name="not-a-judge",
        )


def test_end_to_end_nlp_run_is_grounded_and_not_a_constant_placeholder() -> None:
    imported = parse_csv(GOLDEN.read_text(encoding="utf-8"), source_ref=GOLDEN.name)

    report = evaluate_conversations(
        imported.conversations, profile_id="benchmark", judge_name="nlp"
    ).to_dict()

    assert report["judge"]["name"] == "nlp"
    assert report["judge"]["placeholder"] is False
    assert "local NLP judge" in report["judge"]["note"]
    assert report["judge_usage"] is None
    assert report["evidence"]["judge_findings"] > 0
    assert report["evidence"]["valid_pct"] == 100
    scores = [item["score"] for item in report["conversations"] if item["score"] is not None]
    assert len(set(scores)) > 1, "heuristic scores must vary with the conversation content"
    assert any(
        "/" not in finding["rationale"] and "placeholder" not in finding["rationale"].lower()
        for conversation in report["conversations"]
        for finding in conversation["findings"]
        if finding["source"].startswith("judge:")
    )
