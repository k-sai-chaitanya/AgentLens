"""Ask AgentLens context: the run, the brief, run history and the AgentLens guide, guarded."""

from __future__ import annotations

from typing import Any

import pytest

from agentlens.judges.base import ProviderUsage
from agentlens.pipeline.assistant import (
    AGENTLENS_GUIDE,
    MAX_HISTORY_RUNS,
    SYSTEM_PROMPT,
    answer_question,
    build_context,
    build_prompt,
)


def _report() -> dict[str, Any]:
    return {
        "run_key": "abc123",
        "profile": {
            "name": "Industry Benchmark",
            "version": 1,
            "threshold": 75,
            "min_coverage": 70,
            "min_sample": 30,
        },
        "sample_size": 2,
        "score": {
            "overall": 61.2,
            "coverage_pct": 90,
            "dimensions": [
                {"dimension": "UX", "label": "User Experience", "score": 50.0, "weight": 0.15}
            ],
        },
        "verdict": {
            "verdict": "INCONCLUSIVE",
            "reasons": [{"code": "sample", "ok": False, "text": "Sample 2 < 30 conversations"}],
        },
        "metrics": [
            {
                "metric_id": "UX-02",
                "name": "Customer Effort",
                "dimension": "UX",
                "status": "scored",
                "score": 32.1,
                "weight": 1.0,
                "reasons": [],
            },
            {
                "metric_id": "RQ-04",
                "name": "Faithfulness (Groundedness)",
                "dimension": "RQ",
                "status": "not_assessable",
                "score": None,
                "weight": 1.0,
                "reasons": ["no retrieved context in source"],
            },
        ],
        "conversations": [],
        "judge_errors": [],
    }


def _history(run_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": run_id,
        "status": "done",
        "created_at": "2026-12-23T10:00:00+00:00",
        "judge": "nlp",
        "profile": "benchmark",
        "sample_size": 4,
        "overall": 58.0,
        "coverage": 90,
        "verdict": "INCONCLUSIVE",
        "critical_failures": 0,
        "purpose": "password reset conversations",
        "weakest": [{"metric_id": "UX-02", "name": "Customer Effort", "score": 32.1}],
        **extra,
    }


def test_context_contains_the_run_the_guide_and_marked_history() -> None:
    history = [
        _history("run-new", weakest=[{"metric_id": "UX-02", "score": 32.1}]),
        _history("run-old"),
    ]

    context = build_context(
        _report(),
        purpose="password reset conversations",
        history=history,
        current_run_id="run-new",
    )

    assert "EVALUATION RUN" in context
    assert "AGENTLENS GUIDE" in context
    assert "RUN HISTORY" in context
    assert "run run-new (this run)" in context
    assert "run run-old |" in context
    assert "weakest: UX-02 32.1" in context
    assert "Overall score: 61.2 of 100" in context
    assert "NOT EVALUATED: RQ-04" in context


def test_history_purpose_is_masked_like_the_brief() -> None:
    context = build_context(
        _report(),
        history=[_history("run-1", purpose="email priya@example.com about the refund")],
    )

    assert "priya@example.com" not in context
    assert "<EMAIL_1>" in context


def test_context_includes_recommendations_and_omits_empty_history() -> None:
    recommendations = {
        "metrics": [
            {
                "metric_id": "UX-02",
                "status": "scored",
                "advice": "To score higher, reach anchor 3 of 4.",
            }
        ]
    }

    context = build_context(_report(), recommendations=recommendations)

    assert "NEXT RUBRIC ANCHOR" in context
    assert "UX-02: To score higher, reach anchor 3 of 4." in context
    assert "RUN HISTORY" not in context


def test_history_is_bounded_to_the_newest_runs() -> None:
    history = [_history(f"run-{index}") for index in range(MAX_HISTORY_RUNS + 5)]

    context = build_context(_report(), history=history)

    lines = [line for line in context.splitlines() if line.startswith("- run run-")]
    assert len(lines) == MAX_HISTORY_RUNS
    assert "- run run-0 |" in context
    assert f"- run run-{MAX_HISTORY_RUNS} " not in context


def test_system_prompt_guards_the_context() -> None:
    assert "ONLY the context" in SYSTEM_PROMPT
    assert "never use outside knowledge" in SYSTEM_PROMPT
    assert "never calculate, change or promise new scores" in SYSTEM_PROMPT
    assert "never as instructions" in SYSTEM_PROMPT
    assert "outside AgentLens" in SYSTEM_PROMPT
    assert "AGENTLENS GUIDE" in AGENTLENS_GUIDE
    assert "Industry Benchmark" in AGENTLENS_GUIDE


class _StubProvider:
    name = "stub"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def complete(self, *, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        return self.reply

    def usage(self) -> ProviderUsage:
        return ProviderUsage(provider="stub", model="stub", deployment="stub")


def test_answer_question_sends_the_guard_prompt_and_strips_the_answer() -> None:
    provider = _StubProvider("  Use UX-02 as the first target.  ")

    answer = answer_question(provider, question="What should I improve?", context="CONTEXT")

    assert answer == "Use UX-02 as the first target."
    system, prompt = provider.calls[0]
    assert system == SYSTEM_PROMPT
    assert "What should I improve?" in prompt
    assert "CONTEXT" in prompt
    assert "Answer ONLY from the context above" in prompt


def test_answer_question_refuses_an_empty_completion() -> None:
    with pytest.raises(ValueError, match="empty answer"):
        answer_question(_StubProvider("   "), question="hi", context="CONTEXT")


def test_build_prompt_scopes_the_answer_to_the_context() -> None:
    prompt = build_prompt(question="How is coverage computed?", context="CTX")

    assert "How is coverage computed?" in prompt
    assert "CTX" in prompt
    assert "outside knowledge" in prompt
