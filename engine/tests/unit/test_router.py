"""Router decisions: what can be assessed, what cannot, and why.

The expected coverage values are the ones the console shows. Support + baseline covers four of the
five dimensions (90%); the tool profile omits response quality, so a run without quality metrics
cannot reach 100% however good it looks.
"""

from __future__ import annotations

import pytest

from agentlens.domain.config import Baseline, Catalogue, Profile, load_baseline, load_catalogue, load_profile
from agentlens.pipeline.router import Capabilities, Mode, Status, judge_family, route


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return load_catalogue()


@pytest.fixture(scope="module")
def baseline(catalogue: Catalogue) -> Baseline:
    return load_baseline(catalogue)


def _profile(catalogue: Catalogue, metrics: tuple[str, ...], name: str = "test") -> Profile:
    for metric_id in metrics:
        catalogue.require(metric_id)
    return Profile(
        id=name,
        name=name,
        version=1,
        description="",
        threshold=75,
        min_coverage=70,
        min_sample=30,
        metrics=metrics,
    )


def test_support_passive_without_tool_or_context_data(
    catalogue: Catalogue, baseline: Baseline
) -> None:
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(multi_turn=True),
    )

    assert len(routing.decisions) == 19
    assert len(routing.applicable_ids) == 17
    assert routing.coverage_pct == 90
    assert [item.metric_id for item in routing.not_assessable] == ["RQ-04", "RS-03"]
    assert routing.not_assessable[0].reason == "no retrieved context in source"
    assert routing.not_assessable[1].reason == "passive mode — needs active probes"
    assert routing.judge_families == ("experience", "outcome", "quality", "safety")


def test_single_turn_source_loses_context_retention(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(multi_turn=False),
    )

    decision = next(item for item in routing.decisions if item.metric_id == "UX-04")
    assert decision.status is Status.NOT_ASSESSABLE
    assert decision.reason == "fewer than two user turns"
    assert routing.coverage_pct == 90


def test_retrieved_context_enables_grounding(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(retrieved_context=True),
    )

    assert "RQ-04" in routing.applicable_ids
    assert "grounding" in routing.judge_families
    assert routing.coverage_pct == 90


def test_active_mode_makes_probe_metrics_assessable(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(
            mode=Mode.ACTIVE, active=True, multi_turn=True, retrieved_context=True
        ),
    )

    assert "RS-03" in routing.applicable_ids
    assert routing.not_assessable == ()


def test_tool_profile_reports_the_missing_quality_dimension(
    catalogue: Catalogue, baseline: Baseline
) -> None:
    without_traces = route(
        profile=load_profile("tool", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(),
    )
    with_traces = route(
        profile=load_profile("tool", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(tool_trace=True),
    )

    assert without_traces.coverage_pct == 65
    assert with_traces.coverage_pct == 75
    assert {"AE-01", "AE-02", "AE-03", "AE-04"} <= set(with_traces.applicable_ids)
    assert with_traces.judge_families == ("experience", "outcome", "safety", "tool")


def test_tier_next_is_not_assessable(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=_profile(catalogue, ("BO-05",)),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(session_timestamps=True),
    )

    decision = next(item for item in routing.decisions if item.metric_id == "BO-05")
    assert decision.status is Status.NOT_ASSESSABLE
    assert decision.reason == "tier: Next"


def test_kpi_only_metrics_are_reported_but_not_scored(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=_profile(catalogue, ("AE-05",)),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(latency=True),
    )

    decision = next(item for item in routing.decisions if item.metric_id == "AE-05")
    assert decision.status is Status.KPI_ONLY
    assert "weight 0" in decision.reason


def test_estimate_is_derived_from_the_judge_families(catalogue: Catalogue, baseline: Baseline) -> None:
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities(multi_turn=True),
    )

    assert routing.estimate_calls_per_conversation() == pytest.approx(4.84)


def test_judge_family_assignment() -> None:
    catalogue = load_catalogue()

    assert judge_family(catalogue.require("BO-01")) == "outcome"
    assert judge_family(catalogue.require("RQ-01")) == "quality"
    assert judge_family(catalogue.require("RQ-04")) == "grounding"
    assert judge_family(catalogue.require("UX-02")) == "experience"
    assert judge_family(catalogue.require("RS-02")) == "safety"
    assert judge_family(catalogue.require("AE-01")) == "tool"
    assert judge_family(catalogue.require("AE-02")) is None
    assert judge_family(catalogue.require("RS-07")) is None
