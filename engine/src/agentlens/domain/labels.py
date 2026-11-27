"""Human labels: the ground truth calibration is measured against.

A labelled set is a JSON file, deliberately plain so it can be produced by a spreadsheet export or a
review tool without a schema library:

```json
{
  "set": "golden_v1",
  "version": 1,
  "provenance": "human",
  "profile": "support",
  "notes": "labelled by the QA team in November",
  "labels": [
    {
      "conversation_id": "c-1042",
      "content_hash": "1a2b3c4d5e6f7a8b",
      "ratings": {"BO-01": 3, "RQ-01": 2}
    }
  ]
}
```

`provenance` is not decoration. Only `human` labels may gate a release (ADR 0005); `synthetic` labels
exist so the harness itself can be tested, and `model` labels are useful for triage but are not
evidence that a judge agrees with people.

`content_hash` is optional but strongly recommended: when present, calibration refuses to run if the
conversation text no longer hashes to that value. A label set that silently outlives the transcript it
was collected on produces a confident, wrong kappa.

The loader is strict on purpose: an unknown metric, a score outside 0-4, a duplicate conversation or a
rating for a metric that is never scored is a mistake in the set, and silently ignoring it would make
the calibration number wrong in a way nobody notices.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agentlens.domain.agreement import SCORES
from agentlens.domain.config import Catalogue, ConfigurationError

PROVENANCES: tuple[str, ...] = ("human", "synthetic", "model")


@dataclass(frozen=True, slots=True)
class LabelledSet:
    """One versioned set of human (or explicitly non-human) ratings."""

    name: str
    version: int
    provenance: str
    notes: str
    profile: str | None
    labels: Mapping[str, Mapping[str, int]]
    hashes: Mapping[str, str]

    def ratings(self, conversation_id: str) -> Mapping[str, int]:
        return self.labels.get(conversation_id, MappingProxyType({}))

    @property
    def conversation_ids(self) -> tuple[str, ...]:
        return tuple(self.labels)

    @property
    def rating_count(self) -> int:
        return sum(len(ratings) for ratings in self.labels.values())

    @property
    def human(self) -> bool:
        return self.provenance == "human"


def _as_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigurationError(f"{where}: rating must be an integer 0-4, got {value!r}")
    if value not in SCORES:
        raise ConfigurationError(f"{where}: rating {value} is outside 0-4")
    return value


def load_labelled_set(path: Path, catalogue: Catalogue | None = None) -> LabelledSet:
    """Load and validate a labelled set.

    Raises:
        ConfigurationError: for an unreadable file, malformed JSON, or any invalid field.
    """
    if not path.is_file():
        raise ConfigurationError(f"labelled set not found: {path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigurationError(f"{path.name}: cannot read: {exc}") from exc
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"{path.name}: not valid JSON: {exc.msg} at line {exc.lineno}") from exc

    if not isinstance(document, dict):
        raise ConfigurationError(f"{path.name}: expected a JSON object")
    name = str(document.get("set") or "").strip()
    if not name:
        raise ConfigurationError(f"{path.name}: 'set' is required")
    raw_provenance = document.get("provenance")
    provenance = "unknown" if raw_provenance is None else str(raw_provenance).strip().lower()
    if provenance != "unknown" and provenance not in PROVENANCES:
        raise ConfigurationError(
            f"{path.name}: provenance must be one of {', '.join(PROVENANCES)}; got {provenance!r}"
        )
    entries = document.get("labels")
    if not isinstance(entries, list) or not entries:
        raise ConfigurationError(f"{path.name}: 'labels' must be a non-empty list")

    labels: dict[str, dict[str, int]] = {}
    hashes: dict[str, str] = {}
    for position, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise ConfigurationError(f"{path.name}: label {position} must be an object")
        conversation_id = str(entry.get("conversation_id") or "").strip()
        if not conversation_id:
            raise ConfigurationError(f"{path.name}: label {position} has no conversation_id")
        if conversation_id in labels:
            raise ConfigurationError(f"{path.name}: duplicate conversation_id {conversation_id!r}")

        ratings_raw = entry.get("ratings")
        if not isinstance(ratings_raw, dict) or not ratings_raw:
            raise ConfigurationError(f"{path.name}: {conversation_id} has no ratings")
        ratings: dict[str, int] = {}
        for raw_metric, raw_value in ratings_raw.items():
            metric_id = str(raw_metric).strip()
            if not metric_id:
                raise ConfigurationError(f"{path.name}: {conversation_id} has a rating without a metric")
            if metric_id in ratings:
                raise ConfigurationError(f"{path.name}: {conversation_id} rates {metric_id!r} twice")
            if catalogue is not None:
                metric = catalogue.require(metric_id)
                if metric.kpi_only:
                    raise ConfigurationError(
                        f"{path.name}: {conversation_id} rates {metric_id!r}, which is reported as a KPI "
                        "and never scored"
                    )
                if metric.tier.upper() != "MVP":
                    raise ConfigurationError(
                        f"{path.name}: {conversation_id} rates {metric_id!r}, which is tier "
                        f"{metric.tier!r} and never assessed by this build"
                    )
            ratings[metric_id] = _as_int(raw_value, f"{path.name}: {conversation_id} {metric_id}")
        labels[conversation_id] = ratings

        content_hash = entry.get("content_hash")
        if content_hash is not None:
            value = str(content_hash).strip()
            if not value:
                raise ConfigurationError(f"{path.name}: {conversation_id} has an empty content_hash")
            hashes[conversation_id] = value

    version_raw = document.get("version", 1)
    if isinstance(version_raw, bool) or not isinstance(version_raw, int) or version_raw < 1:
        raise ConfigurationError(f"{path.name}: version must be a positive integer")

    profile = document.get("profile")
    return LabelledSet(
        name=name,
        version=version_raw,
        provenance=provenance,
        notes=str(document.get("notes") or "").strip(),
        profile=None if profile is None else str(profile).strip() or None,
        labels=MappingProxyType({key: MappingProxyType(value) for key, value in labels.items()}),
        hashes=MappingProxyType(hashes),
    )


__all__ = ["PROVENANCES", "LabelledSet", "load_labelled_set"]
