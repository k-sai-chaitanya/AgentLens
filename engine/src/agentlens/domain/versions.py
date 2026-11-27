"""Immutable version stamps for anything that changes what a score means.

A run is only comparable with another run when the profile, the rubrics and the judge configuration
are byte-identical. Stamping them with a content hash makes that check a string comparison instead
of a judgement call.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

STAMP_LENGTH = 16


def content_hash(payload: Mapping[str, Any]) -> str:
    """Return a stable 16-character hash of a JSON-serialisable mapping.

    Key order and whitespace do not matter; any change to a value does.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:STAMP_LENGTH]


@dataclass(frozen=True, slots=True)
class VersionStamp:
    """The three versions that decide whether two runs may be compared."""

    profile: str
    rubrics: str
    judges: str

    def as_dict(self) -> dict[str, str]:
        return {"profile": self.profile, "rubrics": self.rubrics, "judges": self.judges}

    def matches(self, other: VersionStamp) -> bool:
        return self.as_dict() == other.as_dict()


def stamp(
    *,
    profile: Mapping[str, Any],
    rubrics: Mapping[str, Any],
    judges: Mapping[str, Any],
) -> VersionStamp:
    """Build a version stamp from the three configuration trees."""
    return VersionStamp(
        profile=content_hash(profile),
        rubrics=content_hash(rubrics),
        judges=content_hash(judges),
    )
