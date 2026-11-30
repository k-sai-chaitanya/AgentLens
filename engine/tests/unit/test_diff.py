"""Two stored runs compare only when a score means the same thing in both."""

from __future__ import annotations

from typing import Any

from agentlens.pipeline.diff import diff_reports


def _report(
    overall: float,
    *,
    profile: tuple[str, int] = ("support", 1),
    judge: str = "fake",
    families: tuple[str, ...] = ("quality",),
    coverage: float = 80.0,
    verdict: str = "INCONCLUSIVE",
    metrics: list[dict[str, Any]] | None = None,
    conversations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "run_key": "k" * 16,
        "created_at": "2026-11-30T12:00:00+00:00",
        "profile": {"id": profile[0], "version": profile[1]},
        "judge": {"name": judge, "families": list(families)},
        "sample_size": len(conversations or []),
        "score": {"overall": overall, "coverage_pct": coverage},
        "verdict": {"verdict": verdict},
        "critical_failures": 0,
        "evidence": {"valid_pct": 100},
        "metrics": metrics or [],
        "conversations": conversations or [],
    }


def test_the_same_configuration_is_comparable_and_signed() -> None:
    before = _report(
        40.0,
        metrics=[{"metric_id": "RQ-01", "name": "Resolution", "status": "scored", "score": 40.0}],
        conversations=[{"conversation_id": "c-1", "score": 40.0}],
    )
    after = _report(
        55.0,
        metrics=[{"metric_id": "RQ-01", "name": "Resolution", "status": "scored", "score": 55.0}],
        conversations=[{"conversation_id": "c-1", "score": 55.0}],
    )

    result = diff_reports(before, after)

    assert result["comparable"] is True
    assert result["reasons"] == []
    assert result["delta"]["overall"] == 15.0
    assert result["metrics"][0]["delta"] == 15.0
    assert result["conversations"][0]["delta"] == 15.0
    assert result["verdict"]["changed"] is False


def test_a_metric_present_in_one_run_has_no_delta() -> None:
    before = _report(40.0, metrics=[{"metric_id": "RQ-01", "status": "scored", "score": 40.0}])
    after = _report(
        40.0,
        metrics=[
            {"metric_id": "RQ-01", "status": "scored", "score": 40.0},
            {"metric_id": "UX-02", "status": "not_assessable", "score": None},
        ],
    )

    rows = {row["metric_id"]: row for row in diff_reports(before, after)["metrics"]}

    assert rows["UX-02"]["before"] is None
    assert rows["UX-02"]["after"] is None
    assert rows["UX-02"]["delta"] is None
    assert rows["RQ-01"]["delta"] == 0.0


def test_a_verdict_change_is_reported() -> None:
    result = diff_reports(_report(40.0, verdict="FAIL"), _report(80.0, verdict="PASS"))

    assert result["verdict"]["changed"] is True
    assert result["verdict"]["before"] == "FAIL"
    assert result["verdict"]["after"] == "PASS"


def test_a_different_profile_is_not_comparable() -> None:
    result = diff_reports(_report(40.0), _report(40.0, profile=("rag", 1)))

    assert result["comparable"] is False
    assert "profiles differ" in result["reasons"][0]


def test_a_different_judge_or_panel_is_not_comparable() -> None:
    other_judge = diff_reports(_report(40.0), _report(40.0, judge="llm"))
    assert other_judge["comparable"] is False
    assert "judges differ" in other_judge["reasons"][0]

    other_panel = diff_reports(_report(40.0), _report(40.0, families=("quality", "safety")))
    assert other_panel["comparable"] is False
    assert "families differ" in other_panel["reasons"][0]
