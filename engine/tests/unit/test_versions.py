"""Version stamps decide comparability, so they must be stable and sensitive in equal measure."""

from __future__ import annotations

import re

from agentlens.domain.versions import VersionStamp, content_hash, stamp

PROFILE = {"id": "support", "weights": {"BO": 35, "RQ": 25, "UX": 15, "RS": 15, "AE": 10}}
RUBRICS = {"BO-01": {"anchors": ["abandoned", "partial", "achieved"]}}
JUDGES = {"panel": ["outcome", "quality", "grounding", "experience", "safety"], "model": "judge-deployment-1"}


def test_hash_is_stable_across_key_order() -> None:
    reordered = {"weights": {"AE": 10, "RS": 15, "UX": 15, "RQ": 25, "BO": 35}, "id": "support"}

    assert content_hash(PROFILE) == content_hash(reordered)


def test_hash_changes_when_a_value_changes() -> None:
    changed = {**PROFILE, "weights": {**PROFILE["weights"], "BO": 40}}

    assert content_hash(PROFILE) != content_hash(changed)


def test_hash_shape() -> None:
    value = content_hash(PROFILE)

    assert re.fullmatch(r"[0-9a-f]{16}", value)


def test_stamp_compares_all_three_versions() -> None:
    first = stamp(profile=PROFILE, rubrics=RUBRICS, judges=JUDGES)
    second = stamp(profile=PROFILE, rubrics=RUBRICS, judges=JUDGES)
    changed_judge = stamp(profile=PROFILE, rubrics=RUBRICS, judges={**JUDGES, "model": "judge-deployment-2"})

    assert first.matches(second)
    assert not first.matches(changed_judge)
    assert first.as_dict()["profile"] == content_hash(PROFILE)


def test_stamp_is_hashable_and_frozen() -> None:
    value = VersionStamp(profile="a", rubrics="b", judges="c")

    assert {value} == {VersionStamp(profile="a", rubrics="b", judges="c")}
