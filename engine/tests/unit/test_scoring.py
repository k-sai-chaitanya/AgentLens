"""Scoring must reproduce the prototype's arithmetic exactly.

The expected values come from `tests/fixtures/scores.json`, which was extracted from the UI after
its coverage rule was made single-sourced. If these tests fail, the engine and the console disagree
about what a score means.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from agentlens.domain.metrics import TOTAL_WEIGHT, Dimension, dimension_of
from agentlens.domain.scoring import score

Fixture = Callable[[str], Any]


def _run_scores(fixture: Fixture, index: int) -> dict[str, float]:
    scores = fixture("metric_scores.json")["scores"]
    return {metric_id: values[index] for metric_id, values in scores.items()}


def test_weights_sum_to_one() -> None:
    assert abs(TOTAL_WEIGHT - 1.0) < 1e-9


@pytest.mark.parametrize(("index", "expected_overall"), [(0, 83.06), (1, 75.78)])
def test_support_profile_matches_prototype(fixture: Fixture, index: int, expected_overall: float) -> None:
    result = score(_run_scores(fixture, index))

    assert result.overall == pytest.approx(expected_overall, abs=0.01)
    assert result.overall_rounded == (83 if index == 0 else 76)
    assert result.coverage_pct == 90


def test_dimension_scores_match_prototype(fixture: Fixture) -> None:
    expected = fixture("scores.json")["v15"]["dim"]
    result = score(_run_scores(fixture, 0))

    for dimension in Dimension:
        entry = result.dimension(dimension)
        if dimension.value in expected:
            assert entry is not None
            assert entry.score == pytest.approx(expected[dimension.value], abs=0.01)
        else:
            assert entry is None


def test_coverage_is_the_weight_of_scored_dimensions(fixture: Fixture) -> None:
    only_quality = {k: v[0] for k, v in fixture("metric_scores.json")["scores"].items() if k.startswith("RQ")}
    result = score(only_quality)

    assert result.coverage_pct == 25
    assert result.overall == pytest.approx(sum(only_quality.values()) / len(only_quality))


def test_weight_is_not_redistributed_between_dimensions(fixture: Fixture) -> None:
    scores = fixture("metric_scores.json")["scores"]
    quality = {k: v[0] for k, v in scores.items() if k.startswith("RQ")}
    with_outcome = {**quality, **{k: v[0] for k, v in scores.items() if k.startswith("BO")}}

    without = score(quality)
    with_both = score(with_outcome)
    rq_without = without.dimension(Dimension.RQ)
    rq_with = with_both.dimension(Dimension.RQ)

    assert rq_without is not None
    assert rq_with is not None
    assert rq_without.score == pytest.approx(rq_with.score)
    assert without.coverage_pct == 25
    assert with_both.coverage_pct == 60


def test_metric_prefix_maps_to_a_dimension() -> None:
    assert dimension_of("BO-01") is Dimension.BO
    assert dimension_of("RQ-04") is Dimension.RQ
    assert dimension_of("RS-02") is Dimension.RS
    assert dimension_of("AE-06") is Dimension.AE


def test_unknown_prefix_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown dimension prefix"):
        dimension_of("ZZ-01")


def test_out_of_range_and_empty_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        score({"BO-01": 101})
    with pytest.raises(ValueError, match="no metric scores"):
        score({})


def test_preference_weight_moves_the_mean_inside_a_dimension_only() -> None:
    values = {"RQ-01": 100.0, "RQ-02": 0.0}

    weighted = score(values, weights={"RQ-01": 3.0})

    quality = weighted.dimension(Dimension.RQ)
    assert quality is not None
    assert quality.score == pytest.approx(75.0)
    assert quality.metric_ids == ("RQ-01", "RQ-02")
    assert weighted.coverage_pct == 25  # the dimension model is untouched


def test_weights_of_one_are_the_default_arithmetic_mean() -> None:
    values = {"RQ-01": 100.0, "RQ-02": 0.0, "BO-01": 50.0}

    assert score(values).overall == pytest.approx(
        score(values, weights={"RQ-01": 1.0, "RQ-02": 1.0}).overall
    )


def test_a_weight_for_a_metric_outside_the_values_is_ignored() -> None:
    values = {"RQ-01": 100.0, "RQ-02": 0.0}

    assert score(values, weights={"BO-01": 9.0}).overall == pytest.approx(50.0)


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf")])
def test_invalid_preference_weight_is_rejected(bad: float) -> None:
    with pytest.raises(ValueError, match="positive number"):
        score({"RQ-01": 100.0}, weights={"RQ-01": bad})
