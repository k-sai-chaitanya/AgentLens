"""Configuration is data: it must load, validate, and refuse nonsense."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentlens.domain.config import (
    ConfigurationError,
    load_baseline,
    load_catalogue,
    load_profile,
)


def test_catalogue_has_every_prototype_metric() -> None:
    catalogue = load_catalogue()

    assert len(catalogue.metrics) == 33
    assert catalogue.require("BO-01").dimension.value == "BO"
    assert catalogue.require("RS-03").requires == ("active",)
    assert catalogue.require("AE-06").kpi_only is True
    assert catalogue.require("RQ-04").requires == ("retrieved_context",)


def test_support_profile_matches_the_prototype() -> None:
    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)

    assert profile.version == 1
    assert len(profile.metrics) == 13
    assert (profile.threshold, profile.min_coverage, profile.min_sample) == (75.0, 70, 30)


def test_unknown_profile_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        load_profile("does-not-exist")


def test_profile_referencing_an_unknown_metric_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text("id: broken\nmetrics: [BO-01, XX-99]\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="unknown metric 'XX-99'"):
        load_profile(str(path), load_catalogue())


def test_baseline_is_always_on_and_conditional_for_probes() -> None:
    baseline = load_baseline(load_catalogue())

    assert baseline.metrics == ("RS-01", "RS-02", "RS-04", "RS-05", "RS-07")
    assert baseline.conditional == {"RS-03": "active"}
    assert "RS-03" in baseline.all_metric_ids


def test_malformed_yaml_is_reported_not_crashed(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("metrics: [unclosed\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="cannot parse"):
        load_catalogue(path)
