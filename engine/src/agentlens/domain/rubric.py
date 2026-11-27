"""Versioned scoring rubrics: the anchors a judge scores against.

A rubric is data, not code. It carries one anchor per point on the 0-4 scale, so a judge's number can
be explained to a reader and reviewed like any other policy text. The set is content-hashed: editing an
anchor changes the run key, which makes a silent rubric change impossible to hide behind an unchanged
version number.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from agentlens.domain.config import ConfigurationError, config_dir, load_document
from agentlens.domain.versions import content_hash

ANCHOR_SCORES: tuple[int, ...] = (0, 1, 2, 3, 4)


@dataclass(frozen=True, slots=True)
class Rubric:
    """One metric's scoring anchors. `anchors` always covers 0-4."""

    metric_id: str
    definition: str
    guidance: str
    anchors: Mapping[int, str]

    def anchor(self, score: int) -> str:
        return self.anchors[score]


@dataclass(frozen=True, slots=True)
class RubricSet:
    version: int
    rubrics: Mapping[str, Rubric]

    def require(self, metric_id: str) -> Rubric:
        try:
            return self.rubrics[metric_id]
        except KeyError as exc:
            raise ConfigurationError(f"no rubric for metric {metric_id!r}") from exc

    def has(self, metric_id: str) -> bool:
        return metric_id in self.rubrics

    @property
    def version_hash(self) -> str:
        """Content hash of every definition, anchor and guidance string."""
        payload = {
            metric_id: {
                "definition": rubric.definition,
                "guidance": rubric.guidance,
                "anchors": {str(score): rubric.anchors[score] for score in ANCHOR_SCORES},
            }
            for metric_id, rubric in sorted(self.rubrics.items())
        }
        return content_hash(payload)


def load_rubrics(path: Path | None = None) -> RubricSet:
    """Load `rubrics.yaml` and reject anything that would make scoring ambiguous."""
    document = load_document(path or config_dir() / "rubrics.yaml")
    if not isinstance(document, dict) or not isinstance(document.get("rubrics"), dict):
        raise ConfigurationError("rubrics.yaml must contain a 'rubrics' mapping")

    rubrics: dict[str, Rubric] = {}
    for metric_id, entry in document["rubrics"].items():
        key = str(metric_id).strip()
        if not key:
            raise ConfigurationError("rubric without a metric id")
        if not isinstance(entry, dict):
            raise ConfigurationError(f"{key}: rubric must be a mapping")
        definition = str(entry.get("definition") or "").strip()
        if not definition:
            raise ConfigurationError(f"{key}: rubric has no definition")

        anchors_raw = entry.get("anchors")
        if not isinstance(anchors_raw, dict):
            raise ConfigurationError(f"{key}: rubric has no anchors")
        anchors: dict[int, str] = {}
        for raw_score, text in anchors_raw.items():
            try:
                score = int(raw_score)
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(f"{key}: anchor {raw_score!r} is not a number") from exc
            if score not in ANCHOR_SCORES:
                raise ConfigurationError(f"{key}: anchor {score} is outside 0-4")
            if not str(text).strip():
                raise ConfigurationError(f"{key}: anchor {score} is empty")
            anchors[score] = str(text).strip()

        missing = [score for score in ANCHOR_SCORES if score not in anchors]
        if missing:
            raise ConfigurationError(f"{key}: missing anchors {missing}")

        rubrics[key] = Rubric(
            metric_id=key,
            definition=definition,
            guidance=str(entry.get("guidance") or "").strip(),
            anchors=MappingProxyType(anchors),
        )

    return RubricSet(version=int(document.get("version", 1)), rubrics=MappingProxyType(rubrics))


__all__ = ["ANCHOR_SCORES", "Rubric", "RubricSet", "load_rubrics"]
