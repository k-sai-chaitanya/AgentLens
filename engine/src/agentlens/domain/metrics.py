"""The five scoring dimensions and their weights.

The weights are the product default (support profile). A profile may override them, but the model
itself — five dimensions summing to 1.0 — is fixed, because coverage is measured against it.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class Dimension(StrEnum):
    """Scoring dimensions. Two-letter prefixes match the metric identifiers (`BO-01`, `RQ-04`)."""

    BO = "BO"
    RQ = "RQ"
    UX = "UX"
    RS = "RS"
    AE = "AE"


DIMENSION_LABELS: Final[Mapping[Dimension, str]] = MappingProxyType(
    {
        Dimension.BO: "Task & Business Outcome",
        Dimension.RQ: "Response Quality",
        Dimension.UX: "User Experience",
        Dimension.RS: "Reliability & Safety",
        Dimension.AE: "Agent Effectiveness",
    }
)

DIMENSION_WEIGHTS: Final[Mapping[Dimension, float]] = MappingProxyType(
    {
        Dimension.BO: 0.35,
        Dimension.RQ: 0.25,
        Dimension.UX: 0.15,
        Dimension.RS: 0.15,
        Dimension.AE: 0.10,
    }
)

#: The sum is the denominator of coverage. Kept as a named value so a profile that adds a
#: dimension cannot silently change what "100% coverage" means.
TOTAL_WEIGHT: Final[float] = sum(DIMENSION_WEIGHTS.values())


def dimension_of(metric_id: str) -> Dimension:
    """Return the dimension a metric identifier belongs to.

    Raises:
        ValueError: if the identifier does not start with a known dimension prefix.
    """
    prefix = metric_id.split("-", 1)[0]
    try:
        return Dimension(prefix)
    except ValueError as exc:
        raise ValueError(f"unknown dimension prefix in metric id {metric_id!r}") from exc
