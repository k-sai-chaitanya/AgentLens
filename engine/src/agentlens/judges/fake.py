"""A deterministic fake judge for building and testing the pipeline without a model.

It is honest about what it is: every metric receives the same placeholder score and a rationale that
says no model was called. It is not a heuristic evaluator and must never be presented as one. Its job
is to make the plumbing — masking, evidence verification, aggregation, verdicts — exercisable before an
Azure endpoint exists, exactly as the provider seam intends.
"""

from __future__ import annotations

from collections.abc import Sequence

from agentlens.domain.config import Metric
from agentlens.domain.evidence import MIN_QUOTE_CHARS, Citation
from agentlens.ingest.mask import MaskedConversation
from agentlens.judges.base import Finding

PLACEHOLDER_SCORE = 3
PLACEHOLDER_CONFIDENCE = 0.62
PLACEHOLDER_RATIONALE = (
    "Fake judge placeholder: a fixed score from the fake provider, not an assessment of the "
    "conversation. Use a model-backed judge for findings that mean anything."
)
MAX_QUOTE_CHARS = 90


def _quote(text: str) -> str | None:
    """Take the first words of a turn, long enough to verify and short enough to read."""
    words = text.strip().split()
    quote = ""
    for word in words:
        candidate = f"{quote} {word}".strip()
        if len(candidate) > MAX_QUOTE_CHARS:
            break
        quote = candidate
    if len(quote) < MIN_QUOTE_CHARS or len(quote.split()) < 2:
        return None
    return quote


class FakeJudge:
    """Scores every metric in its family with one stable placeholder value."""

    def __init__(self, *, family: str, metrics: Sequence[Metric]) -> None:
        if not metrics:
            raise ValueError(f"judge {family!r} needs at least one metric")
        self.family = family
        self.name = "fake"
        self.metric_ids = tuple(metric.id for metric in metrics)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        citation: tuple[Citation, ...] = ()
        for turn in masked.turns:
            if turn.role != "assistant":
                continue
            quote = _quote(turn.display_text)
            if quote is not None:
                citation = (Citation(turn=turn.index, quote=quote),)
                break
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=PLACEHOLDER_SCORE,
                confidence=PLACEHOLDER_CONFIDENCE,
                rationale=PLACEHOLDER_RATIONALE,
                citations=citation,
            )
            for metric_id in self.metric_ids
        )


__all__ = [
    "PLACEHOLDER_CONFIDENCE",
    "PLACEHOLDER_RATIONALE",
    "PLACEHOLDER_SCORE",
    "FakeJudge",
]
