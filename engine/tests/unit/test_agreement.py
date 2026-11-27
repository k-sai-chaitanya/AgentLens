"""Agreement maths: weighted kappa on a five-point ordinal scale, including the undefined cases."""

from __future__ import annotations

import pytest

from agentlens.domain.agreement import agreement, quadratic_weighted_kappa


def test_hand_computed_quadratic_weighted_kappa() -> None:
    # po = (1 + 0.9375 + 0.9375 + 1 + 1) / 5 = 0.975
    # pe = 0.4*0.6875 + 0.2*0.85 + 0.2*0.8875 + 0.2*0.5875 = 0.74
    # kappa = (0.975 - 0.74) / (1 - 0.74) = 0.235 / 0.26
    pairs = [(0, 0), (0, 1), (1, 2), (2, 2), (4, 4)]

    kappa, note = quadratic_weighted_kappa(pairs)

    assert kappa == pytest.approx(0.235 / 0.26, rel=1e-12)
    assert note == ""


def test_perfect_agreement_is_one() -> None:
    kappa, note = quadratic_weighted_kappa([(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)])

    assert kappa == pytest.approx(1.0)
    assert note == ""


def test_systematic_one_point_shift_is_high_but_not_perfect() -> None:
    pairs = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 4)]

    result = agreement(pairs)

    assert result.exact_pct == 20.0
    assert result.within_one_pct == 100.0
    assert result.kappa is not None
    assert 0.0 < result.kappa < 1.0


def test_no_better_than_chance_is_zero() -> None:
    kappa, _ = quadratic_weighted_kappa([(4, 4), (4, 0), (0, 4), (0, 0)])

    assert kappa == pytest.approx(0.0)


def test_one_category_everywhere_leaves_kappa_undefined() -> None:
    kappa, note = quadratic_weighted_kappa([(4, 4), (4, 4), (4, 4)])

    assert kappa is None
    assert "one category" in note


def test_no_pairs_is_reported_not_zeroed() -> None:
    result = agreement([])

    assert result.n == 0
    assert result.kappa is None
    assert result.exact_pct is None
    assert result.mean_abs_error is None
    assert result.note == "no scored pairs"


def test_mean_absolute_error_is_on_the_raw_scale() -> None:
    result = agreement([(4, 2), (3, 3)])

    assert result.mean_abs_error == pytest.approx(1.0)
    assert result.exact == 1
    assert result.within_one == 1


@pytest.mark.parametrize("value", [-1, 5, 3.0, "3", True])
def test_invalid_rating_is_refused(value: object) -> None:
    with pytest.raises(ValueError):
        agreement([(value, 3)])  # type: ignore[list-item]
