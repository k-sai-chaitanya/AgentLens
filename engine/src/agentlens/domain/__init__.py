"""Domain rules: the parts that must be true regardless of where the numbers come from."""

from agentlens.domain.scoring import DimensionScore, ScoreResult, score
from agentlens.domain.verdict import (
    MIN_COVERAGE,
    MIN_SAMPLE,
    PASS_THRESHOLD,
    Reason,
    Verdict,
    VerdictResult,
    decide,
)

__all__ = [
    "MIN_COVERAGE",
    "MIN_SAMPLE",
    "PASS_THRESHOLD",
    "DimensionScore",
    "Reason",
    "ScoreResult",
    "Verdict",
    "VerdictResult",
    "decide",
    "score",
]
