"""Comparing two evaluation reports (ADR 0003: a diff of records is the version comparison).

The comparison is arithmetic on stored values and runs in the server, never in the browser: the
console and `/v1` render what this returns. Two runs are only comparable when the things that decide
what a score means are identical — profile and version, judge and judge families. When they are not,
the reasons are returned and the caller is expected to refuse to present a number.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def diff_reports(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    reasons = _comparability_reasons(before, after)
    return {
        "comparable": not reasons,
        "reasons": reasons,
        "before": _side(before),
        "after": _side(after),
        "delta": {
            "overall": _delta(_overall(before), _overall(after)),
            "coverage_pct": _delta(_coverage(before), _coverage(after)),
        },
        "verdict": {
            "before": _verdict(before),
            "after": _verdict(after),
            "changed": _verdict(before) != _verdict(after),
        },
        "metrics": _metrics(before, after),
        "conversations": _conversations(before, after),
    }


def _side(report: Mapping[str, Any]) -> dict[str, Any]:
    profile = _dict(report.get("profile"))
    judge = _dict(report.get("judge"))
    evidence = _dict(report.get("evidence"))
    return {
        "run_key": report.get("run_key"),
        "created_at": report.get("created_at"),
        "profile": {"id": profile.get("id"), "version": profile.get("version")},
        "judge": judge.get("name"),
        "overall": _overall(report),
        "coverage_pct": _coverage(report),
        "verdict": _verdict(report),
        "critical_failures": report.get("critical_failures"),
        "sample_size": report.get("sample_size"),
        "evidence_valid_pct": evidence.get("valid_pct"),
    }


def _comparability_reasons(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    profile_before = _dict(before.get("profile"))
    profile_after = _dict(after.get("profile"))
    if (profile_before.get("id"), profile_before.get("version")) != (
        profile_after.get("id"),
        profile_after.get("version"),
    ):
        reasons.append(
            "profiles differ: "
            f"{profile_before.get('id')} v{profile_before.get('version')} against "
            f"{profile_after.get('id')} v{profile_after.get('version')}"
        )

    judge_before = _dict(before.get("judge"))
    judge_after = _dict(after.get("judge"))
    if judge_before.get("name") != judge_after.get("name"):
        reasons.append(
            f"judges differ: {judge_before.get('name')!r} against {judge_after.get('name')!r}"
        )
    elif list(judge_before.get("families") or []) != list(judge_after.get("families") or []):
        reasons.append("judge families differ: the metrics were not asked of the same panel")
    return reasons


def _metrics(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    first = {str(item.get("metric_id")): item for item in _list(before.get("metrics"))}
    second = {str(item.get("metric_id")): item for item in _list(after.get("metrics"))}
    rows: list[dict[str, Any]] = []
    for metric_id in sorted(set(first) | set(second)):
        left = first.get(metric_id, {})
        right = second.get(metric_id, {})
        rows.append(
            {
                "metric_id": metric_id,
                "name": right.get("name") or left.get("name"),
                "dimension": right.get("dimension") or left.get("dimension"),
                "before": left.get("score"),
                "after": right.get("score"),
                "delta": _delta(left.get("score"), right.get("score")),
                "status_before": left.get("status"),
                "status_after": right.get("status"),
            }
        )
    return rows


def _conversations(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    first = {
        str(item.get("conversation_id")): item for item in _list(before.get("conversations"))
    }
    second = {
        str(item.get("conversation_id")): item for item in _list(after.get("conversations"))
    }
    rows: list[dict[str, Any]] = []
    for conversation_id in sorted(set(first) | set(second)):
        left = first.get(conversation_id, {}).get("score")
        right = second.get(conversation_id, {}).get("score")
        rows.append(
            {
                "conversation_id": conversation_id,
                "before": left,
                "after": right,
                "delta": _delta(left, right),
            }
        )
    return rows


def _delta(before: object, after: object) -> float | None:
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return None
    return round(float(after) - float(before), 2)


def _overall(report: Mapping[str, Any]) -> object:
    return _dict(report.get("score")).get("overall")


def _coverage(report: Mapping[str, Any]) -> object:
    return _dict(report.get("score")).get("coverage_pct")


def _verdict(report: Mapping[str, Any]) -> object:
    return _dict(report.get("verdict")).get("verdict")


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


__all__ = ["diff_reports"]
