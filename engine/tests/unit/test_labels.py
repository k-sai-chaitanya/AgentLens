"""Labelled sets are the ground truth, so the loader refuses anything that would skew the number."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentlens.domain.config import ConfigurationError, load_catalogue
from agentlens.domain.labels import load_labelled_set


def _write(tmp_path: Path, document: dict[str, Any], name: str = "labels.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _document(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "set": "golden_v1",
        "version": 2,
        "provenance": "human",
        "profile": "support",
        "notes": "labelled by QA",
        "labels": [{"conversation_id": "c-1", "ratings": {"BO-01": 3, "RQ-01": 2}}],
    }
    document.update(overrides)
    return document


def test_valid_set_loads_with_its_provenance(tmp_path: Path) -> None:
    result = load_labelled_set(_write(tmp_path, _document()), load_catalogue())

    assert (result.name, result.version, result.provenance) == ("golden_v1", 2, "human")
    assert result.profile == "support"
    assert result.human is True
    assert result.rating_count == 2
    assert result.ratings("c-1")["BO-01"] == 3
    assert result.ratings("missing") == {}
    assert result.hashes == {}


def test_content_hash_is_kept_for_verification(tmp_path: Path) -> None:
    document = _document(
        labels=[
            {
                "conversation_id": "c-1",
                "content_hash": "a" * 64,
                "ratings": {"BO-01": 3},
            }
        ]
    )

    result = load_labelled_set(_write(tmp_path, document))

    assert result.hashes == {"c-1": "a" * 64}


def test_empty_content_hash_is_refused(tmp_path: Path) -> None:
    document = _document(
        labels=[{"conversation_id": "c-1", "content_hash": "  ", "ratings": {"BO-01": 3}}]
    )

    with pytest.raises(ConfigurationError, match="empty content_hash"):
        load_labelled_set(_write(tmp_path, document))


def test_missing_file_is_a_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        load_labelled_set(tmp_path / "nope.json")


def test_malformed_json_names_the_line(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    path.write_text('{"set": "x", "labels": [', encoding="utf-8")

    with pytest.raises(ConfigurationError, match="not valid JSON"):
        load_labelled_set(path)


def test_file_that_is_not_utf8_is_a_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    path.write_bytes(b'{"set": "\xff"}')

    with pytest.raises(ConfigurationError, match="cannot read"):
        load_labelled_set(path)


def test_set_name_is_required(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="'set' is required"):
        load_labelled_set(_write(tmp_path, _document(set="")))


def test_provenance_must_be_known(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="provenance must be one of"):
        load_labelled_set(_write(tmp_path, _document(provenance="vibes")))


@pytest.mark.parametrize("provenance", ["human", "synthetic", "model"])
def test_every_declared_provenance_is_accepted(tmp_path: Path, provenance: str) -> None:
    result = load_labelled_set(_write(tmp_path, _document(provenance=provenance)))

    assert result.provenance == provenance


def test_missing_provenance_is_unknown_and_cannot_gate(tmp_path: Path) -> None:
    document = _document()
    del document["provenance"]

    result = load_labelled_set(_write(tmp_path, document))

    assert result.provenance == "unknown"
    assert result.human is False


def test_duplicate_conversation_is_refused(tmp_path: Path) -> None:
    document = _document(
        labels=[
            {"conversation_id": "c-1", "ratings": {"BO-01": 3}},
            {"conversation_id": "c-1", "ratings": {"BO-02": 3}},
        ]
    )

    with pytest.raises(ConfigurationError, match="duplicate conversation_id"):
        load_labelled_set(_write(tmp_path, document))


def test_unknown_metric_is_refused(tmp_path: Path) -> None:
    document = _document(labels=[{"conversation_id": "c-1", "ratings": {"XX-99": 3}}])

    with pytest.raises(ConfigurationError, match="unknown metric"):
        load_labelled_set(_write(tmp_path, document), load_catalogue())


def test_kpi_only_metric_cannot_be_labelled(tmp_path: Path) -> None:
    document = _document(labels=[{"conversation_id": "c-1", "ratings": {"AE-06": 3}}])

    with pytest.raises(ConfigurationError, match="reported as a KPI"):
        load_labelled_set(_write(tmp_path, document), load_catalogue())


def test_metric_from_a_later_tier_cannot_be_labelled(tmp_path: Path) -> None:
    document = _document(labels=[{"conversation_id": "c-1", "ratings": {"BO-05": 3}}])

    with pytest.raises(ConfigurationError, match="tier 'Next'"):
        load_labelled_set(_write(tmp_path, document), load_catalogue())


@pytest.mark.parametrize("rating", [5, -1, "3", 3.0, True])
def test_rating_must_be_an_integer_on_the_scale(tmp_path: Path, rating: object) -> None:
    document = _document(labels=[{"conversation_id": "c-1", "ratings": {"BO-01": rating}}])

    with pytest.raises(ConfigurationError, match="rating"):
        load_labelled_set(_write(tmp_path, document))


def test_empty_ratings_are_refused(tmp_path: Path) -> None:
    document = _document(labels=[{"conversation_id": "c-1", "ratings": {}}])

    with pytest.raises(ConfigurationError, match="has no ratings"):
        load_labelled_set(_write(tmp_path, document))


def test_version_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="version must be a positive integer"):
        load_labelled_set(_write(tmp_path, _document(version=0)))
