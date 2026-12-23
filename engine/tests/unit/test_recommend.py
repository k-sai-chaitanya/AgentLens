"""Recommendations, metric selection and preference weights over a real (fake-judge) report."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agentlens.api.runs import evaluate_conversations, profile_with_metrics, profiles
from agentlens.domain.config import ConfigurationError, load_catalogue
from agentlens.domain.custom import CustomMetric, parse_custom_metrics
from agentlens.domain.metrics import Dimension
from agentlens.ingest import parse_csv
from agentlens.pipeline.recommend import build_recommendations

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"


def _conversations() -> list[Any]:
    imported = parse_csv(GOLDEN.read_text(encoding="utf-8"), source_ref=GOLDEN.name)
    return list(imported.conversations)[:2]


def _report(*, profile_id: str = "support", **overrides: Any) -> dict[str, Any]:
    return evaluate_conversations(
        _conversations(), profile_id=profile_id, judge_name="fake", **overrides
    ).to_dict()


def test_recommendations_explain_every_metric_with_evidence_and_advice() -> None:
    report = _report()

    recommendations = build_recommendations(report)

    assert {item["metric_id"] for item in recommendations["metrics"]} == {
        item["metric_id"] for item in report["metrics"]
    }
    scored = [item for item in recommendations["metrics"] if item["status"] == "scored"]
    assert scored, "the fake judge still produces scored metrics"
    first = scored[0]
    assert first["how"].startswith("Scored from 2 conversation findings")
    assert "raw" in first["how"]
    assert first["advice"]
    assert first["next_anchor"] is not None or first["score"] == 100.0
    assert first["findings"], "each scored metric carries the evidence behind it"
    finding = first["findings"][0]
    assert finding["conversation_id"]
    assert finding["rationale"]
    assert finding["citations"], "a scored finding always has a verified quote"
    assert finding["citations"][0]["turn"] >= 1
    assert finding["citations"][0]["quote"]


def test_missing_metadata_becomes_a_disclaimer_with_advice() -> None:
    report = _report()

    recommendations = build_recommendations(report)

    disclaimer = {item["metric_id"]: item for item in recommendations["disclaimer"]}
    assert "RQ-04" in disclaimer
    assert "retrieved context" in disclaimer["RQ-04"]["reason"]
    assert "retrieved context" in disclaimer["RQ-04"]["advice"]
    assert "RS-03" in disclaimer
    assert "active probes" in disclaimer["RS-03"]["reason"]
    blocked = next(item for item in recommendations["metrics"] if item["metric_id"] == "RQ-04")
    assert blocked["status"] == "not_assessable"
    assert blocked["score"] is None


def test_priority_lists_the_lowest_scoring_metrics() -> None:
    recommendations = build_recommendations(_report())

    scored = [item for item in recommendations["metrics"] if item["status"] == "scored"]
    scores = [float(item["score"]) for item in scored]
    assert scores == sorted(scores), "lowest score first"
    assert len(recommendations["priority"]) == min(3, len(scored))


def test_metric_selection_narrows_the_scope_and_the_baseline_stays_on() -> None:
    report = _report(metric_ids=["RQ-01", "RQ-02", "RQ-03"])

    profile_decisions = report["routing"]["decisions"]
    selected = {item["metric_id"] for item in profile_decisions}
    assert {"RQ-01", "RQ-02", "RQ-03"} <= selected
    assert "BO-01" not in selected
    assert "RS-01" in selected, "the safety baseline cannot be removed by a selection"
    dimensions = {item["dimension"] for item in report["score"]["dimensions"]}
    assert "RQ" in dimensions and "BO" not in dimensions
    assert report["score"]["coverage_pct"] == 40


def test_weights_are_recorded_and_change_the_run_key() -> None:
    default = _report()
    weighted = _report(weights={"BO-01": 2.0})
    same = _report(weights={"BO-01": 1.0})

    assert weighted["run_key"] != default["run_key"]
    assert same["run_key"] == default["run_key"], "a weight of 1.0 is the default and changes nothing"
    recorded = {item["metric_id"]: item["weight"] for item in weighted["metrics"]}
    assert recorded["BO-01"] == 2.0
    assert recorded["RQ-01"] == 1.0
    assert all(item["weight"] == 1.0 for item in default["metrics"])


def test_brief_context_is_stored_masked_and_changes_the_run_key() -> None:
    plain = _report()
    purpose_only = _report(purpose="password resets")
    context = "Reset policy. Escalate to priya.sharma@example.com when the account stays locked."
    with_context = _report(purpose="password resets", context=context, context_name="policy.txt")
    again = _report(purpose="password resets", context=context, context_name="policy.txt")

    assert "brief" not in plain
    assert purpose_only["brief"]["purpose"] == "password resets"
    assert with_context["run_key"] != purpose_only["run_key"]
    assert with_context["run_key"] == again["run_key"]
    brief = with_context["brief"]
    assert brief["context"]["name"] == "policy.txt"
    assert "priya.sharma@example.com" not in brief["context"]["text"]
    assert "[EMAIL_1]" in brief["context"]["text"]
    assert brief["context"]["pii_masked"] >= 1


def test_a_user_defined_metric_is_scored_with_generic_anchors_and_explained() -> None:
    custom = (
        CustomMetric(
            id="RQ-USR1",
            name="Acknowledges frustration first",
            dimension=Dimension.RQ,
            definition="The assistant acknowledges the user's frustration before answering.",
        ),
    )

    report = _report(profile_id="benchmark", custom_metrics=custom)
    plain = _report(profile_id="benchmark")

    assert report["run_key"] != plain["run_key"]
    assert report["custom_metrics"] == [custom[0].to_dict()]
    scored = {item["metric_id"]: item for item in report["metrics"]}["RQ-USR1"]
    assert scored["status"] == "scored"
    recommendations = build_recommendations(report)
    card = next(item for item in recommendations["metrics"] if item["metric_id"] == "RQ-USR1")
    assert card["definition"] == custom[0].definition
    assert card["next_anchor"] is not None
    assert card["next_anchor"]["raw"] == 4
    assert card["findings"][0]["conversation_id"]


def test_custom_metrics_are_validated_against_the_packaged_catalogue() -> None:
    catalogue = load_catalogue()
    good = parse_custom_metrics(
        [
            {
                "id": "UX-USR1",
                "name": "Plain language",
                "dimension": "UX",
                "definition": "Answers avoid internal jargon and explain acronyms on first use.",
            }
        ],
        catalogue,
    )
    assert good[0].dimension is Dimension.UX

    for bad in (
        {"id": "RQ-USR1", "name": "x", "dimension": "BO", "definition": "enough text here"},
        {"id": "BO-01", "name": "Collision", "dimension": "BO", "definition": "enough text here"},
        {"id": "BO-USR1", "name": "", "dimension": "BO", "definition": "enough text here"},
        {"id": "BO-USR1", "name": "Short", "dimension": "BO", "definition": "tiny"},
        {
            "id": "BO-USR1",
            "name": "Duplicate",
            "dimension": "BO",
            "definition": "enough text here",
        },
    ):
        entries = [bad, bad] if bad["name"] == "Duplicate" else [bad]
        with pytest.raises(ConfigurationError):
            parse_custom_metrics(entries, catalogue)


def test_unknown_metric_ids_and_bad_weights_are_rejected() -> None:
    with pytest.raises(ConfigurationError):
        profile_with_metrics("support", ["ZZ-99"])
    with pytest.raises(ConfigurationError):
        profile_with_metrics("support", [])
    with pytest.raises(ConfigurationError):
        evaluate_conversations(
            _conversations(), profile_id="support", judge_name="fake", weights={"ZZ-99": 2.0}
        )
    with pytest.raises(ValueError, match="weight"):
        evaluate_conversations(
            _conversations(), profile_id="support", judge_name="fake", weights={"BO-01": 0}
        )
    assert "support" in profiles()
