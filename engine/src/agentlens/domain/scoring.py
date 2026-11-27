"""Aggregation: metric scores to dimension scores to one comparable overall score.

Rules encoded here, and nowhere else:

* a dimension score is the arithmetic mean of its scored metrics;
* the overall score is the weighted mean of the *present* dimensions, renormalised by their weight;
* coverage is the weight of the present dimensions over the full model weight.

Weight is never moved *between* dimensions. If a dimension has no scored metric it is excluded and
coverage drops, which is what makes two runs with different coverage visibly incomparable.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from agentlens.domain.metrics import (
    DIMENSION_LABELS,
    DIMENSION_WEIGHTS,
    TOTAL_WEIGHT,
    Dimension,
    dimension_of,
)


def round_half_up(value: float) -> int:
    """Round the way the UI does (JavaScript `Math.round`), not the way Python's `round` does."""
    return math.floor(value + 0.5)


@dataclass(frozen=True, slots=True)
class DimensionScore:
    """One dimension's contribution to a run."""

    dimension: Dimension
    score: float
    weight: float
    metric_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """A run's scores. `overall` is unrounded; render it with `overall_rounded`."""

    overall: float
    coverage_pct: int
    dimensions: tuple[DimensionScore, ...]

    @property
    def overall_rounded(self) -> int:
        return round_half_up(self.overall)

    @property
    def scored_weight(self) -> float:
        return sum(d.weight for d in self.dimensions)

    def dimension(self, dimension: Dimension) -> DimensionScore | None:
        """Return the score for one dimension, or None when it was not scored."""
        for entry in self.dimensions:
            if entry.dimension is dimension:
                return entry
        return None

    def to_dict(self) -> dict[str, object]:
        """The score block the CLI and the console both render."""
        return {
            "overall": round(self.overall, 2),
            "overall_rounded": self.overall_rounded,
            "coverage_pct": self.coverage_pct,
            "dimensions": [
                {
                    "dimension": entry.dimension.value,
                    "label": DIMENSION_LABELS[entry.dimension],
                    "score": round(entry.score, 2),
                    "weight": entry.weight,
                    "metric_ids": list(entry.metric_ids),
                }
                for entry in self.dimensions
            ],
        }


def score(values: Mapping[str, float]) -> ScoreResult:
    """Aggregate metric scores (0-100) into dimension and overall scores.

    Args:
        values: metric identifier to score on the 0-100 scale. Only metrics that were actually
            assessed belong here; anything excluded must be absent, not zero.

    Raises:
        ValueError: for an empty input, an unknown metric prefix, or a value outside 0-100.
    """
    if not values:
        raise ValueError("no metric scores to aggregate")

    grouped: dict[Dimension, list[tuple[str, float]]] = {}
    for metric_id, value in values.items():
        if not math.isfinite(value) or not 0.0 <= value <= 100.0:
            raise ValueError(f"score for {metric_id!r} must be between 0 and 100, got {value!r}")
        grouped.setdefault(dimension_of(metric_id), []).append((metric_id, float(value)))

    dimensions: list[DimensionScore] = []
    weighted_total = 0.0
    present_weight = 0.0
    for dimension, entries in grouped.items():
        weight = DIMENSION_WEIGHTS[dimension]
        mean = sum(value for _, value in entries) / len(entries)
        dimensions.append(
            DimensionScore(
                dimension=dimension,
                score=mean,
                weight=weight,
                metric_ids=tuple(metric_id for metric_id, _ in entries),
            )
        )
        weighted_total += mean * weight
        present_weight += weight

    return ScoreResult(
        overall=weighted_total / present_weight,
        coverage_pct=round_half_up(present_weight / TOTAL_WEIGHT * 100),
        dimensions=tuple(dimensions),
    )
