"""Assembling the judge panel from routed metrics."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from agentlens.domain.config import Metric
from agentlens.domain.rubric import RubricSet
from agentlens.judges.base import Judge, JudgeError, ModelProvider
from agentlens.judges.fake import FakeJudge
from agentlens.judges.llm import LLMJudge

JUDGE_NAMES: tuple[str, ...] = ("fake", "llm")


def build_panel(
    *,
    grouped: Mapping[str, Sequence[Metric]],
    rubrics: RubricSet,
    judge_name: str,
    provider: ModelProvider | None = None,
) -> dict[str, Judge]:
    """Build one judge per family.

    Raises:
        JudgeError: for an unknown judge name, an empty family, or `llm` without a provider.
    """
    if judge_name not in JUDGE_NAMES:
        raise JudgeError(f"unknown judge {judge_name!r}; choose from {', '.join(JUDGE_NAMES)}")

    panel: dict[str, Judge] = {}
    for family, metrics in grouped.items():
        if not metrics:
            continue
        if judge_name == "fake":
            panel[family] = FakeJudge(family=family, metrics=metrics)
            continue
        if provider is None:
            raise JudgeError(
                "the llm judge needs a model provider; this build has no endpoint configured. "
                "Use --judge fake to exercise the pipeline."
            )
        panel[family] = LLMJudge(
            family=family,
            metrics=metrics,
            rubrics=rubrics,
            provider=provider,
        )
    return panel


__all__ = ["JUDGE_NAMES", "build_panel"]
