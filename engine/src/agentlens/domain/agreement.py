"""Agreement between a judge and a person on the 0-4 ordinal scale.

The headline statistic is quadratic-weighted Cohen's kappa. On an ordinal scale a one-point
disagreement is a small error and a four-point disagreement is a total one; exact agreement treats
both the same, which is the wrong comparison for a quality score. Quadratic weights encode that
distance, so the number answers "does the judge rank conversations the way a person does?".

Kappa is reported as None, with a reason, when it is undefined: no pairs, or no chance disagreement
at all (every rating in one category). Returning 0.0 in those cases would look like a measurement
that failed rather than one that does not exist.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

SCORES: Final[tuple[int, ...]] = (0, 1, 2, 3, 4)
MAX_DISTANCE: Final[int] = SCORES[-1] - SCORES[0]
DEGENERATE_TOLERANCE: Final[float] = 1e-12


def _weight(left: int, right: int) -> float:
    distance = (left - right) / MAX_DISTANCE
    return 1.0 - distance * distance


def _validate(pair: tuple[int, int]) -> None:
    for value in pair:
        if isinstance(value, bool) or not isinstance(value, int) or value not in SCORES:
            raise ValueError(f"ratings must be integers 0-4, got {value!r}")


def quadratic_weighted_kappa(pairs: Iterable[tuple[int, int]]) -> tuple[float | None, str]:
    """Return `(kappa, note)`. `note` explains why kappa is None, and is empty otherwise.

    Args:
        pairs: `(human, judge)` ratings. Order does not matter; the weights are symmetric.
    """
    items = list(pairs)
    if not items:
        return None, "no scored pairs"
    for pair in items:
        _validate(pair)

    observed = 0.0
    human_counts = dict.fromkeys(SCORES, 0)
    judge_counts = dict.fromkeys(SCORES, 0)
    for human, judge in items:
        observed += _weight(human, judge)
        human_counts[human] += 1
        judge_counts[judge] += 1

    total = len(items)
    observed /= total
    expected = 0.0
    for human in SCORES:
        for judge in SCORES:
            expected += _weight(human, judge) * (human_counts[human] / total) * (judge_counts[judge] / total)

    if abs(1.0 - expected) < DEGENERATE_TOLERANCE:
        return None, "kappa is undefined: every rating falls in one category"
    return (observed - expected) / (1.0 - expected), ""


@dataclass(frozen=True, slots=True)
class Agreement:
    """Agreement for one set of pairs. Percentages are None when there is nothing to divide by."""

    n: int
    exact: int
    within_one: int
    kappa: float | None
    mean_abs_error: float | None
    note: str

    @property
    def exact_pct(self) -> float | None:
        return None if not self.n else 100.0 * self.exact / self.n

    @property
    def within_one_pct(self) -> float | None:
        return None if not self.n else 100.0 * self.within_one / self.n

    def to_dict(self) -> dict[str, object]:
        return {
            "n": self.n,
            "exact_pct": None if self.exact_pct is None else round(self.exact_pct, 2),
            "within_one_pct": None if self.within_one_pct is None else round(self.within_one_pct, 2),
            "kappa": None if self.kappa is None else round(self.kappa, 4),
            "mean_abs_error": None if self.mean_abs_error is None else round(self.mean_abs_error, 3),
            "note": self.note,
        }


def agreement(pairs: Iterable[tuple[int, int]]) -> Agreement:
    """Summarise agreement: exact, within one point, mean absolute error and weighted kappa."""
    items = list(pairs)
    kappa, note = quadratic_weighted_kappa(items)
    if not items:
        return Agreement(n=0, exact=0, within_one=0, kappa=None, mean_abs_error=None, note=note)

    exact = sum(1 for human, judge in items if human == judge)
    within_one = sum(1 for human, judge in items if abs(human - judge) <= 1)
    mean_abs_error = sum(abs(human - judge) for human, judge in items) / len(items)
    return Agreement(
        n=len(items),
        exact=exact,
        within_one=within_one,
        kappa=kappa,
        mean_abs_error=mean_abs_error,
        note=note,
    )


__all__ = ["SCORES", "Agreement", "agreement", "quadratic_weighted_kappa"]
