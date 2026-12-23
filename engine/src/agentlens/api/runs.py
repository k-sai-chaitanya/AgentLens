"""One code path from conversations to a report, shared by the console API and `/v1`.

The console used to open-code the routing and judge setup; the versioned surface needs the same
sequence, so it lives here and both callers use it. Keeping one copy matters: the expected-call
count that the console shows during a run and the report that gets stored must come from the same
routing decision.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from agentlens.domain.config import (
    Catalogue,
    ConfigurationError,
    Profile,
    config_dir,
    load_baseline,
    load_catalogue,
    load_profile,
)
from agentlens.domain.conversation import Conversation
from agentlens.domain.custom import CustomMetric, extend_catalogue, extend_rubrics
from agentlens.domain.rubric import load_rubrics
from agentlens.judges.base import ModelProvider
from agentlens.pipeline.evaluate import DEFAULT_WORKERS, EvaluationReport, evaluate
from agentlens.pipeline.router import Capabilities, Mode, route

ROOT = Path(__file__).resolve().parents[4]
SAMPLE = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"


def profiles() -> dict[str, Profile]:
    """Every packaged profile, keyed by id."""
    catalogue = load_catalogue()
    found: dict[str, Profile] = {}
    for path in sorted((config_dir() / "profiles").glob("*.yaml")):
        profile = load_profile(path.stem, catalogue)
        found[profile.id] = profile
    return found


def benchmark_metric_ids(catalogue: Catalogue | None = None) -> set[str]:
    """The metric ids the industry benchmark covers: the benchmark profile plus the safety baseline."""
    active = catalogue if catalogue is not None else load_catalogue()
    ids: set[str] = set()
    benchmark = profiles().get("benchmark")
    if benchmark is not None:
        ids.update(benchmark.metrics)
    ids.update(load_baseline(active).all_metric_ids)
    return ids


def profile_with_metrics(
    profile_id: str, metric_ids: Sequence[str] | None, catalogue: Catalogue | None = None
) -> Profile:
    """The packaged profile, optionally narrowed or widened to a chosen metric list.

    A preference is a per-run copy: the packaged profile is never written to. Unknown ids are a
    configuration error, and an empty selection is refused because a run needs at least one metric
    of its own (the safety baseline is added by the router and is not part of this list).
    """
    available = profiles()
    if profile_id not in available:
        raise ConfigurationError(
            f"unknown profile {profile_id!r}; choose from {', '.join(sorted(available))}"
        )
    profile = available[profile_id]
    if metric_ids is None:
        return profile
    active_catalogue = catalogue if catalogue is not None else load_catalogue()
    selected = tuple(dict.fromkeys(str(item) for item in metric_ids))
    if not selected:
        raise ConfigurationError("select at least one metric for the run")
    for metric_id in selected:
        active_catalogue.require(metric_id)
    return replace(profile, metrics=selected)


def evaluate_conversations(
    conversations: Sequence[Conversation],
    *,
    profile_id: str,
    judge_name: str,
    provider: ModelProvider | None = None,
    on_routing: Callable[[int], None] | None = None,
    workers: int = DEFAULT_WORKERS,
    metric_ids: Sequence[str] | None = None,
    weights: Mapping[str, float] | None = None,
    purpose: str | None = None,
    context: str | None = None,
    context_name: str | None = None,
    custom_metrics: Sequence[CustomMetric] = (),
) -> EvaluationReport:
    """Route, judge and score. `on_routing` receives the expected judge-call count before any call.

    `metric_ids` and `weights` are optional per-run preferences. Both are validated here so the
    console and `/v1` cannot disagree about what a valid preference is; the report records the
    weights and the run key changes when they change the arithmetic.

    `purpose`, `context` and `context_name` are the optional brief: the stated purpose and the
    masked text of an attached context file. They are stored on the report and read by the judges.

    `custom_metrics` are user-defined metrics for this run: they extend a copy of the catalogue and
    rubric set, join the selection (when `metric_ids` is omitted) and are recorded in the report.
    """
    base_catalogue = load_catalogue()
    custom = tuple(custom_metrics)
    catalogue = extend_catalogue(base_catalogue, custom)
    profile = profile_with_metrics(profile_id, metric_ids, catalogue)
    if metric_ids is None and custom:
        profile = replace(profile, metrics=profile.metrics + tuple(item.id for item in custom))
    baseline = load_baseline(catalogue)
    capabilities = Capabilities.from_conversations(conversations, mode=Mode.PASSIVE)
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=capabilities,
    )
    if on_routing is not None:
        on_routing(len(conversations) * len(routing.judge_families))

    return evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=extend_rubrics(load_rubrics(), custom),
        judge_name=judge_name,
        provider=provider,
        workers=workers,
        weights=weights,
        purpose=purpose,
        context=context,
        context_name=context_name,
        custom_metrics=custom,
    )


__all__ = [
    "SAMPLE",
    "benchmark_metric_ids",
    "evaluate_conversations",
    "profile_with_metrics",
    "profiles",
]

