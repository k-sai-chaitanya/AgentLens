"""Evidence-backed recommendations and the not-evaluated disclaimer for a finished report.

Everything here is deterministic and reads only two things: the stored report and the packaged
rubrics. For a scored metric it explains *how* the number was computed (the judge findings, their
raw 0-4 values and the code arithmetic), *why* it came out that way (the judge's own rationale with
its verified citations) and *what better looks like* (the rubric anchor above the current score).
For a metric the source could not support it gives the reason and what metadata would unlock it.

No model is called in this module, and no score is recomputed here: the numbers are the report's.
"""

from __future__ import annotations

import math
from typing import Any

from agentlens.domain.custom import custom_metrics_from_report, extend_rubrics
from agentlens.domain.metrics import DIMENSION_LABELS, Dimension
from agentlens.domain.rubric import RubricSet, load_rubrics

#: Worst findings shown per metric. The full list is in the report; the tab would be unreadable at 15.
MAX_FINDINGS_PER_METRIC = 6


def _dimension_label(dimension: str) -> str:
    try:
        return DIMENSION_LABELS[Dimension(dimension)]
    except ValueError:
        return dimension or "—"


def _anchor_above(rubric: Any, raw: float | None) -> dict[str, Any] | None:
    """The next rubric anchor above a raw 0-4 value, or None at the top of the scale."""
    if rubric is None or raw is None:
        return None
    target = min(4, math.floor(float(raw)) + 1)
    if float(raw) >= 4.0:
        return None
    return {"raw": target, "text": rubric.anchors[target]}


def _source_label(source: str) -> str:
    if source == "deterministic":
        return "code check"
    if source.startswith("judge:"):
        family = source.split(":", 1)[1]
        return f"{family} judge"
    return source or "evaluator"


def _advice_for(reason: str) -> str:
    text = reason.lower()
    if "retrieved context" in text:
        return (
            "Include the retrieved context each turn was grounded in (a retrieved_context field or "
            "column) so faithfulness and context metrics can be judged."
        )
    if "active probes" in text:
        return "This metric needs active probes (attack traffic); passive evaluation cannot assess it."
    if "tool traces" in text:
        return "Upload conversations that include tool turns so this metric can be scored."
    if "user feedback" in text:
        return "Include the user's feedback or rating for each conversation."
    if "session timestamps" in text:
        return "Include a session timestamp for each conversation."
    if "reference answer" in text:
        return "Include a reference answer per conversation to compare against."
    if "citations" in text:
        return "Include the citations the assistant produced so citation quality can be judged."
    if "fewer than two user turns" in text:
        return "Include multi-turn conversations (at least two user turns) to judge context retention."
    if "repeated trials" in text:
        return "This metric needs repeated trials of the same prompt; a single transcript cannot show it."
    if "latency" in text:
        return "Include per-turn latency so response latency can be reported."
    if "token counts" in text:
        return "Include per-turn token counts so token usage can be reported."
    if "expected tool" in text:
        return "Provide the expected tool sequence to score this metric."
    if "tier" in text:
        return "This metric is planned for a later tier; it is not scored in this release."
    return "Supply the metadata named in the reason to unlock this metric."


def _finding_view(finding: dict[str, Any], conversation_id: str, rubric: Any) -> dict[str, Any]:
    raw = finding.get("raw")
    try:
        raw_value = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        raw_value = 0
    citations = [
        {"turn": citation.get("turn"), "quote": citation.get("quote")}
        for citation in finding.get("citations") or []
        if citation.get("verified")
    ]
    return {
        "conversation_id": conversation_id,
        "raw": raw_value,
        "normalised": round(raw_value * 25.0, 1),
        "confidence": finding.get("confidence"),
        "rationale": str(finding.get("rationale") or ""),
        "source": str(finding.get("source") or ""),
        "source_label": _source_label(str(finding.get("source") or "")),
        "critical": bool(finding.get("critical")),
        "confirmed_critical": bool(finding.get("confirmed_critical")),
        "citations": citations,
        "next_anchor": _anchor_above(rubric, raw_value),
    }


def build_recommendations(
    report: dict[str, Any],
    *,
    rubrics: RubricSet | None = None,
) -> dict[str, Any]:
    """Turn one stored report into a per-metric explanation and improvement view."""
    loaded = rubrics or load_rubrics()
    custom = custom_metrics_from_report(report)
    if custom:
        # User-defined metrics carry their definition in the report, so recommendations can explain
        # them after a restart without the packaged rubric set knowing about them.
        loaded = extend_rubrics(loaded, custom)

    findings_by_metric: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    rejected_by_metric: dict[str, int] = {}
    for conversation in report.get("conversations") or []:
        if not isinstance(conversation, dict):
            continue
        conversation_id = str(conversation.get("conversation_id") or "")
        for finding in conversation.get("findings") or []:
            if isinstance(finding, dict):
                metric_id = str(finding.get("metric_id") or "")
                findings_by_metric.setdefault(metric_id, []).append((conversation_id, finding))
        for finding in conversation.get("rejected") or []:
            if isinstance(finding, dict):
                metric_id = str(finding.get("metric_id") or "")
                rejected_by_metric[metric_id] = rejected_by_metric.get(metric_id, 0) + 1

    scored: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    informational: list[dict[str, Any]] = []
    disclaimer: list[dict[str, Any]] = []

    for row in report.get("metrics") or []:
        if not isinstance(row, dict):
            continue
        metric_id = str(row.get("metric_id") or "")
        dimension = str(row.get("dimension") or "")
        status = str(row.get("status") or "")
        weight = float(row.get("weight", 1.0) or 1.0)
        base: dict[str, Any] = {
            "metric_id": metric_id,
            "name": str(row.get("name") or ""),
            "dimension": dimension,
            "dimension_label": _dimension_label(dimension),
            "status": status,
            "score": row.get("score"),
            "weight": weight,
            "critical": bool(row.get("critical")),
        }

        if status == "scored":
            rubric = loaded.rubrics.get(metric_id)
            pairs = findings_by_metric.get(metric_id, [])
            views = [_finding_view(finding, conversation_id, rubric) for conversation_id, finding in pairs]
            views.sort(key=lambda item: (item["raw"], item["conversation_id"]))
            shown = views[:MAX_FINDINGS_PER_METRIC]
            sources = sorted({view["source_label"] for view in views})
            n_findings = int(row.get("n_assessed") or len(views))
            raw_mean = row.get("raw_mean")
            score = row.get("score")
            parts = [
                f"Scored from {n_findings} conversation finding{'s' if n_findings != 1 else ''}"
                f" ({'; '.join(sources) if sources else 'evaluator'}).",
                "Each finding is judged on the 0-4 rubric and scaled x25; the metric score is the"
                " mean of those findings"
                + (
                    f": raw {float(raw_mean):.2f} of 4 -> {float(score):.1f} of 100."
                    if raw_mean is not None and score is not None
                    else "."
                ),
            ]
            rejected = rejected_by_metric.get(metric_id, 0)
            if rejected:
                parts.append(
                    f"{rejected} rejected judge claim{'s' if rejected != 1 else ''} did not count"
                    " because the cited evidence could not be verified."
                )
            next_anchor = _anchor_above(rubric, raw_mean)
            entry = {
                **base,
                "n_assessed": n_findings,
                "n_findings_total": len(views),
                "raw_mean": raw_mean,
                "how": " ".join(parts),
                "next_anchor": next_anchor,
                "advice": (
                    f"To score higher, reach anchor {next_anchor['raw']} of 4: {next_anchor['text']}"
                    if next_anchor
                    else "Already at the top rubric anchor (4 of 4)."
                ),
                "definition": rubric.definition if rubric is not None else "",
                "findings": shown,
                "rejected_claims": rejected,
            }
            scored.append(entry)
            continue

        reasons = [str(reason) for reason in row.get("reasons") or [] if str(reason).strip()]
        reason = "; ".join(reasons) or "not assessable in this source"
        if status == "kpi_only":
            informational.append(
                {
                    **base,
                    "reasons": reasons,
                    "reason": reason,
                    "advice": "Reported for information only; KPI metrics carry no score weight.",
                }
            )
            continue

        advice = " ".join(dict.fromkeys(_advice_for(item) for item in reasons)) or _advice_for(reason)
        entry = {**base, "reasons": reasons, "reason": reason, "advice": advice}
        blocked.append(entry)
        disclaimer.append(
            {
                "metric_id": metric_id,
                "name": str(row.get("name") or ""),
                "dimension": dimension,
                "dimension_label": _dimension_label(dimension),
                "reason": reason,
                "advice": advice,
            }
        )

    scored.sort(key=lambda item: (float(item["score"]) if item["score"] is not None else 101.0,
                                 -item["weight"], item["metric_id"]))
    priority = [
        {
            "metric_id": item["metric_id"],
            "name": item["name"],
            "score": item["score"],
            "weight": item["weight"],
            "advice": item["advice"],
        }
        for item in scored[:3]
    ]

    return {
        "run_key": report.get("run_key"),
        "profile": report.get("profile"),
        "verdict": report.get("verdict"),
        "score": report.get("score"),
        "disclaimer": disclaimer,
        "priority": priority,
        "metrics": [*scored, *blocked, *informational],
    }


__all__ = ["MAX_FINDINGS_PER_METRIC", "build_recommendations"]
