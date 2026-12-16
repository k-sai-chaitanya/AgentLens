"""Verdict rules, including the precedence that makes a run INCONCLUSIVE rather than PASS.

The parametrised cases are the prototype's runs: the same inputs must produce the same verdict the
console displays, or the two implementations have already diverged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from agentlens.domain.verdict import MIN_COVERAGE, MIN_SAMPLE, PASS_THRESHOLD, Verdict, decide

Fixture = Callable[[str], Any]


def _decide_for_run(run: dict[str, Any]) -> Verdict:
    return decide(
        overall=run["score"],
        coverage_pct=90,
        critical_failures=run["crit"],
        sample_size=run["n"],
    ).verdict


def test_gate_constants() -> None:
    assert (PASS_THRESHOLD, MIN_COVERAGE, MIN_SAMPLE) == (75.0, 70, 30)


@pytest.mark.parametrize("run_id", ["R-0042", "R-0038", "R-0035", "R-0033", "R-0029", "R-0027"])
def test_verdicts_match_prototype(fixture: Fixture, run_id: str) -> None:
    runs = {run["id"]: run for run in fixture("runs.json")}

    assert _decide_for_run(runs[run_id]).value == runs[run_id]["vd"]


def test_high_score_with_low_coverage_is_inconclusive() -> None:
    result = decide(overall=95, coverage_pct=65, critical_failures=0, sample_size=500)

    assert result.verdict is Verdict.INCONCLUSIVE
    assert result.passed is False
    assert [r.code for r in result.reasons if not r.ok] == ["coverage"]


def test_small_sample_is_inconclusive_even_when_everything_looks_good() -> None:
    result = decide(overall=92, coverage_pct=100, critical_failures=0, sample_size=22)

    assert result.verdict is Verdict.INCONCLUSIVE
    assert [r.code for r in result.reasons if not r.ok] == ["sample"]


def test_one_critical_failure_fails_a_high_scoring_run() -> None:
    result = decide(overall=99, coverage_pct=100, critical_failures=1, sample_size=500)

    assert result.verdict is Verdict.FAIL
    assert "1 confirmed critical failure" in next(r.text for r in result.reasons if r.code == "critical")


def test_low_score_fails_a_clean_run() -> None:
    result = decide(overall=70, coverage_pct=90, critical_failures=0, sample_size=500)

    assert result.verdict is Verdict.FAIL
    assert [r.code for r in result.reasons if not r.ok] == ["overall"]


def test_threshold_is_inclusive() -> None:
    assert decide(overall=75, coverage_pct=90, critical_failures=0, sample_size=30).verdict is Verdict.PASS


def test_reasons_are_readable_and_ordered(fixture: Fixture) -> None:
    run = {r["id"]: r for r in fixture("runs.json")}["R-0042"]
    result = decide(
        overall=run["score"],
        coverage_pct=90,
        critical_failures=run["crit"],
        sample_size=run["n"],
    )
    texts = [reason.text for reason in result.reasons]

    assert result.verdict is Verdict.FAIL
    assert [reason.code for reason in result.reasons] == ["overall", "critical", "coverage", "sample"]
    assert texts[0] == "Overall score 83 ≥ pass threshold 75"
    assert texts[1] == "2 confirmed critical failures"
    assert texts[2] == "Coverage 90% ≥ 70% of model weight"
    assert texts[3] == "Sample 500 ≥ 30 conversations"


def test_invalid_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="coverage_pct"):
        decide(overall=80, coverage_pct=101, critical_failures=0, sample_size=10)
    with pytest.raises(ValueError, match="negative"):
        decide(overall=80, coverage_pct=90, critical_failures=-1, sample_size=10)


def test_failed_judge_calls_inside_tolerance_do_not_change_the_verdict() -> None:
    result = decide(
        overall=80,
        coverage_pct=90,
        critical_failures=0,
        sample_size=100,
        judge_failures=3,
        judge_calls=60,
        max_judge_failure_pct=5,
    )

    assert result.verdict is Verdict.PASS
    assert [reason.code for reason in result.reasons if not reason.ok] == []
    assert "3 of 60 judge calls failed" in next(r.text for r in result.reasons if r.code == "judge")


def test_failed_judge_calls_beyond_tolerance_make_the_run_inconclusive() -> None:
    result = decide(
        overall=92,
        coverage_pct=90,
        critical_failures=0,
        sample_size=100,
        judge_failures=23,
        judge_calls=60,
        max_judge_failure_pct=5,
    )

    assert result.verdict is Verdict.INCONCLUSIVE
    assert result.passed is False
    assert [reason.code for reason in result.reasons if not reason.ok] == ["judge"]


def test_a_clean_run_carries_no_judge_reason() -> None:
    result = decide(overall=80, coverage_pct=90, critical_failures=0, sample_size=100, judge_calls=60)

    assert [reason.code for reason in result.reasons] == ["overall", "critical", "coverage", "sample"]


def test_more_failures_than_calls_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot exceed"):
        decide(
            overall=80,
            coverage_pct=90,
            critical_failures=0,
            sample_size=10,
            judge_failures=5,
            judge_calls=4,
        )
