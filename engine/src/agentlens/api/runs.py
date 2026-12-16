"""One code path from conversations to a report, shared by the console API and `/v1`.

The console used to open-code the routing and judge setup; the versioned surface needs the same
sequence, so it lives here and both callers use it. Keeping one copy matters: the expected-call
count that the console shows during a run and the report that gets stored must come from the same
routing decision.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from agentlens.domain.config import (
    ConfigurationError,
    Profile,
    config_dir,
    load_baseline,
    load_catalogue,
    load_profile,
)
from agentlens.domain.conversation import Conversation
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


def evaluate_conversations(
    conversations: Sequence[Conversation],
    *,
    profile_id: str,
    judge_name: str,
    provider: ModelProvider | None = None,
    on_routing: Callable[[int], None] | None = None,
    workers: int = DEFAULT_WORKERS,
) -> EvaluationReport:
    """Route, judge and score. `on_routing` receives the expected judge-call count before any call."""
    catalogue = load_catalogue()
    available = profiles()
    if profile_id not in available:
        raise ConfigurationError(
            f"unknown profile {profile_id!r}; choose from {', '.join(sorted(available))}"
        )
    profile = available[profile_id]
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
        rubrics=load_rubrics(),
        judge_name=judge_name,
        provider=provider,
        workers=workers,
    )


__all__ = ["SAMPLE", "evaluate_conversations", "profiles"]

