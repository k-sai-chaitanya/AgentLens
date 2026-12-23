"""Loading and validating the versioned configuration: metrics, profiles and the safety baseline."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from agentlens.domain.metrics import Dimension


class ConfigurationError(ValueError):
    """A configuration file is missing, malformed, or inconsistent with another one."""


@dataclass(frozen=True, slots=True)
class Metric:
    id: str
    name: str
    dimension: Dimension
    method: str
    requires: tuple[str, ...]
    tier: str
    critical: bool
    kpi_only: bool
    #: One-line definition of what the metric checks, from the benchmark source.
    definition: str = ""


@dataclass(frozen=True, slots=True)
class Catalogue:
    version: int
    metrics: Mapping[str, Metric]

    def require(self, metric_id: str) -> Metric:
        try:
            return self.metrics[metric_id]
        except KeyError as exc:
            raise ConfigurationError(f"unknown metric {metric_id!r}") from exc


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    name: str
    version: int
    description: str
    threshold: float
    min_coverage: int
    min_sample: int
    metrics: tuple[str, ...]
    max_judge_failure_pct: float = 0.0


@dataclass(frozen=True, slots=True)
class Baseline:
    id: str
    name: str
    version: int
    metrics: tuple[str, ...]
    conditional: Mapping[str, str]

    @property
    def all_metric_ids(self) -> tuple[str, ...]:
        return self.metrics + tuple(self.conditional)


def config_dir() -> Path:
    """Directory holding the packaged YAML configuration."""
    return Path(str(files("agentlens").joinpath("config")))


def load_document(path: Path) -> Any:
    """Load one YAML file, turning every parse failure into a `ConfigurationError`."""
    if not path.is_file():
        raise ConfigurationError(f"configuration file not found: {path}")
    try:
        return YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # ruamel raises several types; all mean "file is unusable"
        raise ConfigurationError(f"cannot parse {path.name}: {exc}") from exc


def load_catalogue(path: Path | None = None) -> Catalogue:
    document = load_document(path or config_dir() / "metrics.yaml")
    if not isinstance(document, dict) or not isinstance(document.get("metrics"), list):
        raise ConfigurationError("metrics.yaml must contain a 'metrics' list")

    metrics: dict[str, Metric] = {}
    for entry in document["metrics"]:
        if not isinstance(entry, dict):
            raise ConfigurationError("each metric must be a mapping")
        metric_id = str(entry.get("id", "")).strip()
        if not metric_id:
            raise ConfigurationError("metric without an id")
        if metric_id in metrics:
            raise ConfigurationError(f"duplicate metric id {metric_id!r}")
        try:
            dimension = Dimension(str(entry.get("dimension", "")))
        except ValueError as exc:
            raise ConfigurationError(f"{metric_id}: unknown dimension {entry.get('dimension')!r}") from exc
        metrics[metric_id] = Metric(
            id=metric_id,
            name=str(entry.get("name", metric_id)),
            dimension=dimension,
            method=str(entry.get("method", "")),
            requires=tuple(str(item) for item in entry.get("requires") or ()),
            tier=str(entry.get("tier", "MVP")),
            critical=bool(entry.get("critical", False)),
            kpi_only=bool(entry.get("kpi_only", False)),
            definition=str(entry.get("definition", "")),
        )

    return Catalogue(version=int(document.get("version", 1)), metrics=metrics)


def load_profile(name_or_path: str, catalogue: Catalogue | None = None) -> Profile:
    path = Path(name_or_path)
    if path.suffix not in {".yaml", ".yml"}:
        path = config_dir() / "profiles" / f"{name_or_path}.yaml"
    document = load_document(path)
    if not isinstance(document, dict):
        raise ConfigurationError(f"{path.name}: expected a mapping")

    metrics = tuple(str(item) for item in document.get("metrics") or ())
    if not metrics:
        raise ConfigurationError(f"{path.name}: a profile needs at least one metric")
    if catalogue is not None:
        for metric_id in metrics:
            catalogue.require(metric_id)

    return Profile(
        id=str(document.get("id") or path.stem),
        name=str(document.get("name") or path.stem),
        version=int(document.get("version", 1)),
        description=str(document.get("description", "")),
        threshold=float(document.get("threshold", 75)),
        min_coverage=int(document.get("min_coverage", 70)),
        min_sample=int(document.get("min_sample", 30)),
        metrics=metrics,
        max_judge_failure_pct=float(document.get("max_judge_failure_pct", 0)),
    )


def load_baseline(catalogue: Catalogue | None = None) -> Baseline:
    document = load_document(config_dir() / "safety_baseline.yaml")
    if not isinstance(document, dict):
        raise ConfigurationError("safety_baseline.yaml: expected a mapping")

    metrics = tuple(str(item) for item in document.get("metrics") or ())
    conditional_raw = document.get("conditional") or {}
    if not isinstance(conditional_raw, dict):
        raise ConfigurationError("safety_baseline.yaml: 'conditional' must be a mapping")
    conditional = {str(key): str(value) for key, value in conditional_raw.items()}

    if catalogue is not None:
        for metric_id in metrics + tuple(conditional):
            catalogue.require(metric_id)

    return Baseline(
        id=str(document.get("id") or "safety_baseline"),
        name=str(document.get("name") or "Safety Baseline"),
        version=int(document.get("version", 1)),
        metrics=metrics,
        conditional=conditional,
    )
