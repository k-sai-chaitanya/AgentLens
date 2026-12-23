"""Grounded answers about one evaluation run ("Ask AgentLens").

The assistant is a bounded reader of a finished report: it turns the run's scores, metric statuses,
findings and verified citations into a compact context, and asks the configured model to answer the
person's question from that context only. It never writes or changes a score.

If no model endpoint is configured there is no answer: the caller gets a ConfigurationError and the
console says so instead of inventing one.
"""

from __future__ import annotations

from typing import Any

from agentlens.ingest.mask import mask_text
from agentlens.judges.base import ModelProvider

MAX_QUESTION_CHARS = 2000
MAX_ANSWER_CHARS = 4000
MAX_CONTEXT_CHARS = 18_000
MAX_SUMMARY_CHARS = 280
MAX_QUOTE_CHARS = 160
#: The brief is background for the answer, bounded so the findings still fit the context budget.
MAX_PURPOSE_CHARS = 1200
MAX_FILE_CONTEXT_CHARS = 3000

SYSTEM_PROMPT = (
    "You are AgentLens, an evaluation agent in the Agentic AI Platform. "
    "You answer questions about ONE finished evaluation run, using only the run context provided. "
    "Rules: cite metric ids, conversation ids and turn numbers when you refer to evidence; "
    "quote numbers exactly as given and never calculate new scores; "
    "if the context does not contain the answer, say so plainly and say what would be needed; "
    "be concise (at most about 180 words), plain text, and actionable."
)


def _clip(text: object, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _metric_line(metric: dict[str, Any]) -> str:
    reasons = "; ".join(str(item) for item in metric.get("reasons") or [])
    score = metric.get("score")
    score_text = f"{score} of 100" if score is not None else "no score"
    parts = [
        f"- {metric.get('metric_id')} {metric.get('name')} [{metric.get('dimension')}]",
        f"status {metric.get('status')}",
        score_text,
        f"weight {metric.get('weight', 1.0)}",
    ]
    if reasons:
        parts.append(f"reason: {reasons}")
    return " | ".join(parts)


def build_context(
    report: dict[str, Any],
    *,
    purpose: str | None = None,
    context: str | None = None,
    recommendations: dict[str, Any] | None = None,
) -> str:
    """A compact, bounded digest of one report (and its brief) for the model to answer from.

    The purpose and the attached context file are masked before they enter the prompt: the
    assistant sees the same kind of placeholders the judges saw, never raw personal data.
    """
    profile_raw = report.get("profile")
    profile: dict[str, Any] = profile_raw if isinstance(profile_raw, dict) else {}
    score_raw = report.get("score")
    score_block: dict[str, Any] = score_raw if isinstance(score_raw, dict) else {}
    verdict_raw = report.get("verdict")
    verdict: dict[str, Any] = verdict_raw if isinstance(verdict_raw, dict) else {}

    lines: list[str] = [
        "EVALUATION RUN",
        (
            f"Profile: {profile.get('name')} v{profile.get('version')} "
            f"(pass threshold {profile.get('threshold')}, minimum coverage {profile.get('min_coverage')}%, "
            f"minimum sample {profile.get('min_sample')} conversations)"
        ),
        f"Conversations evaluated: {report.get('sample_size')}",
    ]
    if purpose and str(purpose).strip():
        _display, analysis, _counts = mask_text(str(purpose))
        lines.append(
            f"Person's stated purpose for these conversations: {_clip(analysis, MAX_PURPOSE_CHARS)}"
        )
    if context and str(context).strip():
        _display, analysis, _counts = mask_text(str(context))
        lines.append(
            "REFERENCE CONTEXT SUPPLIED WITH THE BRIEF (background, never evidence): "
            + _clip(analysis, MAX_FILE_CONTEXT_CHARS)
        )
    lines.append(
        f"Overall score: {score_block.get('overall')} of 100 | coverage: "
        f"{score_block.get('coverage_pct')}% of model weight | verdict: {verdict.get('verdict')}"
    )
    for reason in verdict.get("reasons") or []:
        if isinstance(reason, dict):
            lines.append(
                f"  Verdict rule {'met' if reason.get('ok') else 'NOT met'}: {reason.get('text')}"
            )
    dimensions = score_block.get("dimensions") or []
    if dimensions:
        lines.append("DIMENSIONS:")
        for dimension in dimensions:
            if isinstance(dimension, dict):
                lines.append(
                    f"- {dimension.get('dimension')} {dimension.get('label')}: "
                    f"{dimension.get('score')} of 100, weight {dimension.get('weight')}"
                )

    lines.append("METRICS (id, name, dimension, status, score, weight, reason):")
    metrics = [item for item in report.get("metrics") or [] if isinstance(item, dict)]
    for metric in metrics:
        lines.append(_metric_line(metric))

    # Findings: worst first per metric so the evidence budget goes to what a person would ask about.
    by_metric: dict[str, list[dict[str, Any]]] = {}
    rejected = 0
    for conversation in report.get("conversations") or []:
        if not isinstance(conversation, dict):
            continue
        conversation_id = str(conversation.get("conversation_id") or "")
        rejected += len(conversation.get("rejected") or [])
        for finding in conversation.get("findings") or []:
            if isinstance(finding, dict):
                entry = dict(finding)
                entry["conversation_id"] = conversation_id
                by_metric.setdefault(str(finding.get("metric_id") or ""), []).append(entry)

    lines.append(
        "FINDINGS (verified evidence; worst first; every quote shown was matched to its turn in code):"
    )
    budget = MAX_CONTEXT_CHARS
    used = sum(len(line) + 1 for line in lines)
    for metric in sorted(metrics, key=lambda item: (item.get("score") is None, item.get("score") or 0)):
        metric_id = str(metric.get("metric_id") or "")
        findings = sorted(
            by_metric.get(metric_id, []),
            key=lambda item: (int(item.get("raw") or 0), str(item.get("conversation_id"))),
        )[:2]
        for finding in findings:
            quotes = [
                f'turn {citation.get("turn")}: "{_clip(citation.get("quote"), MAX_QUOTE_CHARS)}"'
                for citation in finding.get("citations") or []
                if citation.get("verified")
            ]
            line = (
                f"- {metric_id} in {finding.get('conversation_id')}: raw {finding.get('raw')} of 4 "
                f"({finding.get('normalised')} of 100), confidence {finding.get('confidence')} | "
                f"why: {_clip(finding.get('rationale'), MAX_SUMMARY_CHARS)}"
                + (f" | evidence: {' ; '.join(quotes)}" if quotes else "")
            )
            if used + len(line) + 1 > budget:
                break
            lines.append(line)
            used += len(line) + 1

    if recommendations:
        anchors = []
        for item in recommendations.get("metrics") or []:
            if isinstance(item, dict) and item.get("status") == "scored" and item.get("advice"):
                anchors.append(f"- {item.get('metric_id')}: {_clip(item.get('advice'), 220)}")
        if anchors:
            lines.append("NEXT RUBRIC ANCHOR (what a higher score looks like):")
            lines.extend(anchors[:8])

    not_assessable = [item for item in metrics if item.get("status") == "not_assessable"]
    if not_assessable:
        lines.append(
            "NOT EVALUATED: "
            + "; ".join(
                f"{item.get('metric_id')} ({'; '.join(str(r) for r in item.get('reasons') or [])})"
                for item in not_assessable
            )
        )
    if rejected:
        lines.append(
            f"REJECTED CLAIMS: {rejected} judge finding(s) were rejected because their evidence did "
            "not verify; they did not count toward any score."
        )
    judge_errors = report.get("judge_errors") or []
    if judge_errors:
        lines.append(f"JUDGE ERRORS: {len(judge_errors)} distinct error(s) recorded on this run.")

    return "\n".join(lines)[:MAX_CONTEXT_CHARS]


def build_prompt(*, question: str, context: str) -> str:
    return (
        f"QUESTION FROM THE PERSON:\n{question.strip()}\n\n"
        f"EVALUATION RUN CONTEXT (the only source you may use):\n{context}\n\n"
        "Answer from the context above only."
    )


def answer_question(provider: ModelProvider, *, question: str, context: str) -> str:
    """One model call. The caller handles ProviderError so the HTTP layer can report it honestly."""
    reply = provider.complete(system=SYSTEM_PROMPT, prompt=build_prompt(question=question, context=context))
    text = str(reply or "").strip()
    if not text:
        raise ValueError("the model returned an empty answer")
    return text[:MAX_ANSWER_CHARS]


__all__ = [
    "MAX_ANSWER_CHARS",
    "MAX_QUESTION_CHARS",
    "SYSTEM_PROMPT",
    "answer_question",
    "build_context",
    "build_prompt",
]
