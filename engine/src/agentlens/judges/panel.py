"""Assembling the judge panel from routed metrics."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from agentlens.domain.config import Metric
from agentlens.domain.rubric import RubricSet
from agentlens.ingest.mask import MaskedConversation
from agentlens.judges.base import Finding, Judge, JudgeError, ModelProvider
from agentlens.judges.fake import FakeJudge
from agentlens.judges.llm import LLMJudge
from agentlens.judges.nlp import NLPJudge

JUDGE_NAMES: tuple[str, ...] = ("fake", "nlp", "llm")

MISSING_CONTEXT = "no retrieved context in this conversation"


class GroundingJudge:
    """Answers the grounding family without a model call when the conversation has no context.

    RQ-04 to RQ-07 can only be judged against retrieved context. When the router admits the
    grounding family for a sample but one conversation carries none, a model call would cost
    tokens to return a null for every metric. Each metric then reports `raw=None` with this
    reason, so it is not assessable for the reason that is true, not "no evaluator produced a
    finding".
    """

    def __init__(self, *, family: str, judge: Judge) -> None:
        self.family = family
        self.name = judge.name
        self.metric_ids = judge.metric_ids
        self._judge = judge

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        if any(turn.retrieved_context_analysis for turn in masked.turns):
            return self._judge.evaluate(masked)
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=None,
                confidence=0.0,
                rationale=MISSING_CONTEXT,
                citations=(),
            )
            for metric_id in self.metric_ids
        )


def build_panel(
    *,
    grouped: Mapping[str, Sequence[Metric]],
    rubrics: RubricSet,
    judge_name: str,
    provider: ModelProvider | None = None,
    skip_without_context: bool = False,
    brief: str | None = None,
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
        judge: Judge
        if judge_name == "fake":
            judge = FakeJudge(family=family, metrics=metrics)
        elif judge_name == "nlp":
            judge = NLPJudge(
                family=family,
                metrics=metrics,
                rubrics=rubrics,
                brief=brief,
            )
        else:
            if provider is None:
                raise JudgeError(
                    "the llm judge needs a model provider; this build has no endpoint configured. "
                    "Use --judge fake or --judge nlp to run without a model."
                )
            judge = LLMJudge(
                family=family,
                metrics=metrics,
                rubrics=rubrics,
                provider=provider,
                brief=brief,
            )
        if skip_without_context and family == "grounding":
            judge = GroundingJudge(family=family, judge=judge)
        panel[family] = judge
    return panel


__all__ = ["JUDGE_NAMES", "MISSING_CONTEXT", "GroundingJudge", "build_panel"]
