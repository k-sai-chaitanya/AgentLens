"""User-defined metrics: validated, run-scoped additions to the catalogue and rubric set.

A caller may add metrics of their own to a run (the console's "Add your own metric" form). They
are not written to the packaged configuration: each one becomes an LLM-judged metric on the same
anchored 0-4 scale, inside whichever dimension the user chose, with generic anchors and the user's
definition as the rubric text. Because the rubric set is content-hashed into the run key and the
metric ids are part of the profile snapshot, a different definition can never hide behind an
unchanged run identity.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from agentlens.domain.config import Catalogue, ConfigurationError, Metric
from agentlens.domain.metrics import Dimension
from agentlens.domain.rubric import Rubric, RubricSet

MAX_CUSTOM_METRICS = 20
MAX_NAME_CHARS = 120
MAX_DEFINITION_CHARS = 1000
MIN_DEFINITION_CHARS = 8

#: `{dimension}-{letters/digits}`; the prefix is what `dimension_of` reads when scoring.
_CUSTOM_ID = re.compile(r"^(BO|RQ|UX|RS|AE)-[A-Za-z0-9]{1,16}$")

#: The 0-4 scale every metric uses. The user's definition is what the judge reads; the anchors keep
#: the number explainable in the recommendations tab without asking the user to write five anchors.
CUSTOM_ANCHORS: Mapping[int, str] = MappingProxyType(
    {
        0: "Not met at all — the conversation ignores or contradicts this criterion.",
        1: "Barely met — a brief or mostly incorrect attempt at this criterion.",
        2: "Partly met — the criterion is addressed but with clear gaps.",
        3: "Mostly met — the criterion is satisfied with minor gaps.",
        4: "Fully met — the criterion is satisfied throughout the conversation.",
    }
)

_CUSTOM_GUIDANCE = (
    "User-defined metric. Judge the conversation against the definition and the anchored 0-4 "
    "scale, and cite the turns you relied on."
)


@dataclass(frozen=True, slots=True)
class CustomMetric:
    """One user-defined metric, validated and scoped to a single run."""

    id: str
    name: str
    dimension: Dimension
    definition: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "dimension": self.dimension.value,
            "definition": self.definition,
        }


def parse_custom_metrics(
    entries: Sequence[Mapping[str, Any]] | None, catalogue: Catalogue
) -> tuple[CustomMetric, ...]:
    """Validate user-defined metrics against the packaged catalogue.

    Raises:
        ConfigurationError: for an unknown dimension, an id whose prefix does not match its
            dimension, an id that collides with a packaged metric or another custom metric, or a
            missing/oversized name or definition.
    """
    if not entries:
        return ()
    if len(entries) > MAX_CUSTOM_METRICS:
        raise ConfigurationError(f"at most {MAX_CUSTOM_METRICS} custom metrics are accepted per run")

    parsed: list[CustomMetric] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping):
            raise ConfigurationError(f"custom metric {index}: expected an object")
        metric_id = str(entry.get("id") or "").strip()
        if not _CUSTOM_ID.fullmatch(metric_id):
            raise ConfigurationError(
                f"custom metric {index}: id {metric_id!r} must look like BO-USR1 "
                "(dimension prefix followed by letters or digits)"
            )
        dimension_raw = str(entry.get("dimension") or "").strip().upper()
        try:
            dimension = Dimension(dimension_raw)
        except ValueError as exc:
            raise ConfigurationError(
                f"custom metric {metric_id}: unknown dimension {dimension_raw!r}; "
                "choose BO, RQ, UX, RS or AE"
            ) from exc
        if not metric_id.startswith(f"{dimension.value}-"):
            raise ConfigurationError(
                f"custom metric {metric_id}: the id prefix must match dimension {dimension.value}"
            )
        if metric_id in catalogue.metrics:
            raise ConfigurationError(f"custom metric {metric_id}: id collides with a packaged metric")
        if metric_id in seen:
            raise ConfigurationError(f"custom metric {metric_id}: duplicate id")
        name = " ".join(str(entry.get("name") or "").split())
        if len(name) < 2:
            raise ConfigurationError(f"custom metric {metric_id}: give the metric a name")
        if len(name) > MAX_NAME_CHARS:
            raise ConfigurationError(
                f"custom metric {metric_id}: name is longer than {MAX_NAME_CHARS} characters"
            )
        definition = " ".join(str(entry.get("definition") or "").split())
        if len(definition) < MIN_DEFINITION_CHARS:
            raise ConfigurationError(
                f"custom metric {metric_id}: describe what the judge should check "
                f"(at least {MIN_DEFINITION_CHARS} characters)"
            )
        if len(definition) > MAX_DEFINITION_CHARS:
            raise ConfigurationError(
                f"custom metric {metric_id}: definition is longer than "
                f"{MAX_DEFINITION_CHARS} characters"
            )
        seen.add(metric_id)
        parsed.append(
            CustomMetric(id=metric_id, name=name, dimension=dimension, definition=definition)
        )
    return tuple(parsed)


def custom_metrics_from_report(report: Mapping[str, Any]) -> tuple[CustomMetric, ...]:
    """Read the custom metric definitions a finished report recorded, ignoring malformed entries."""
    raw = report.get("custom_metrics")
    if not isinstance(raw, list):
        return ()
    parsed: list[CustomMetric] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        metric_id = str(entry.get("id") or "").strip()
        name = str(entry.get("name") or "").strip()
        definition = str(entry.get("definition") or "").strip()
        try:
            dimension = Dimension(str(entry.get("dimension") or "").strip())
        except ValueError:
            continue
        if metric_id and name and definition:
            parsed.append(
                CustomMetric(id=metric_id, name=name, dimension=dimension, definition=definition)
            )
    return tuple(parsed)


def extend_catalogue(catalogue: Catalogue, custom: Sequence[CustomMetric]) -> Catalogue:
    """The packaged catalogue plus the run's custom metrics, without touching the package."""
    if not custom:
        return catalogue
    metrics = dict(catalogue.metrics)
    for item in custom:
        metrics[item.id] = Metric(
            id=item.id,
            name=item.name,
            dimension=item.dimension,
            method="llm",
            requires=(),
            tier="MVP",
            critical=False,
            kpi_only=False,
            definition=item.definition,
        )
    return Catalogue(version=catalogue.version, metrics=MappingProxyType(metrics))


def custom_rubric(metric: CustomMetric) -> Rubric:
    return Rubric(
        metric_id=metric.id,
        definition=metric.definition,
        guidance=_CUSTOM_GUIDANCE,
        anchors=CUSTOM_ANCHORS,
    )


def extend_rubrics(rubrics: RubricSet, custom: Sequence[CustomMetric]) -> RubricSet:
    """The packaged rubrics plus generic anchored rubrics for the run's custom metrics."""
    if not custom:
        return rubrics
    merged = dict(rubrics.rubrics)
    for item in custom:
        merged[item.id] = custom_rubric(item)
    return RubricSet(version=rubrics.version, rubrics=MappingProxyType(merged))


__all__ = [
    "CUSTOM_ANCHORS",
    "MAX_CUSTOM_METRICS",
    "MAX_DEFINITION_CHARS",
    "MAX_NAME_CHARS",
    "MIN_DEFINITION_CHARS",
    "CustomMetric",
    "custom_metrics_from_report",
    "custom_rubric",
    "extend_catalogue",
    "extend_rubrics",
    "parse_custom_metrics",
]
