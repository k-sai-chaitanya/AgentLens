"""Rubrics are configuration: every judged metric has anchors, and a change is visible in the hash."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

import pytest

from agentlens.domain.config import ConfigurationError, load_catalogue
from agentlens.domain.rubric import ANCHOR_SCORES, Rubric, RubricSet, load_rubrics


def test_every_judged_mvp_metric_has_a_rubric() -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()

    judged = [
        metric
        for metric in catalogue.metrics.values()
        if not metric.method.strip().lower().startswith("deterministic")
        and metric.tier.upper() == "MVP"
    ]

    assert judged
    assert [metric.id for metric in judged if not rubrics.has(metric.id)] == []


def test_every_rubric_has_the_full_scale() -> None:
    rubrics = load_rubrics()

    for metric_id, rubric in rubrics.rubrics.items():
        assert tuple(sorted(rubric.anchors)) == ANCHOR_SCORES, metric_id
        assert rubric.definition
        assert all(rubric.anchor(score) for score in ANCHOR_SCORES)


def test_version_hash_is_stable_and_sensitive_to_one_anchor() -> None:
    rubrics = load_rubrics()
    original = rubrics.version_hash

    changed = Rubric(
        metric_id="BO-01",
        definition=rubrics.require("BO-01").definition,
        guidance="",
        anchors=MappingProxyType({**dict(rubrics.require("BO-01").anchors), 4: "Changed anchor."}),
    )
    edited = RubricSet(
        version=rubrics.version,
        rubrics=MappingProxyType({**dict(rubrics.rubrics), "BO-01": changed}),
    )

    assert load_rubrics().version_hash == original
    assert edited.version_hash != original


def test_missing_anchor_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "rubrics.yaml"
    path.write_text(
        "version: 1\nrubrics:\n  BO-01:\n    definition: x\n    anchors:\n"
        "      0: a\n      1: b\n      2: c\n      3: d\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match=r"missing anchors \[4\]"):
        load_rubrics(path)


def test_anchor_outside_the_scale_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "rubrics.yaml"
    path.write_text(
        "version: 1\nrubrics:\n  BO-01:\n    definition: x\n    anchors:\n"
        "      0: a\n      1: b\n      2: c\n      3: d\n      4: e\n      5: f\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="outside 0-4"):
        load_rubrics(path)


def test_missing_rubric_raises_on_require() -> None:
    with pytest.raises(ConfigurationError, match="no rubric for metric 'RS-07'"):
        load_rubrics().require("RS-07")
