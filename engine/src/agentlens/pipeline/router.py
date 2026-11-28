"""The deterministic router (stage S3).

Given a profile, the baseline and what the source actually provides, decide for every metric in
scope whether it can be assessed, and record why. No model is involved: the decision is a data check,
and the reason is part of the output because a reader must be able to see why a dimension is missing.

Coverage is a property of the routing, not of the scores: it is the weight of the dimensions that
have at least one assessable metric, over the full model weight.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from agentlens.domain.config import Baseline, Catalogue, Metric, Profile
from agentlens.domain.conversation import Conversation, Role
from agentlens.domain.metrics import DIMENSION_WEIGHTS, TOTAL_WEIGHT, Dimension
from agentlens.domain.scoring import round_half_up


class Mode(StrEnum):
    PASSIVE = "passive"
    ACTIVE = "active"


class Status(StrEnum):
    APPLICABLE = "applicable"
    NOT_ASSESSABLE = "not_assessable"
    KPI_ONLY = "kpi_only"


_MISSING_REASON: Mapping[str, str] = {
    "active": "passive mode — needs active probes",
    "retrieved_context": "no retrieved context in source",
    "tool_trace": "no tool traces in source",
    "user_feedback": "no user feedback in source",
    "session_timestamps": "no session timestamps in source",
    "reference": "no reference answer in source",
    "citations": "no citations in source",
    "multi_turn": "fewer than two user turns",
    "repeated_trials": "needs repeated trials",
    "latency": "no latency data in source",
    "tokens": "no token counts in source",
    "expected_tools": "no expected tool sequence",
}


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What the source can actually support. Absent data is absent, never assumed."""

    mode: Mode = Mode.PASSIVE
    retrieved_context: bool = False
    tool_trace: bool = False
    user_feedback: bool = False
    session_timestamps: bool = False
    reference: bool = False
    citations: bool = False
    multi_turn: bool = False
    active: bool = False
    repeated_trials: bool = False
    latency: bool = False
    tokens: bool = False
    expected_tools: bool = False

    def has(self, key: str) -> bool:
        flags = {
            "retrieved_context": self.retrieved_context,
            "tool_trace": self.tool_trace,
            "user_feedback": self.user_feedback,
            "session_timestamps": self.session_timestamps,
            "reference": self.reference,
            "citations": self.citations,
            "multi_turn": self.multi_turn,
            "active": self.active or self.mode is Mode.ACTIVE,
            "repeated_trials": self.repeated_trials,
            "latency": self.latency,
            "tokens": self.tokens,
            "expected_tools": self.expected_tools,
        }
        return bool(flags.get(key, False))

    @classmethod
    def from_conversations(
        cls,
        conversations: Iterable[Conversation],
        *,
        mode: Mode = Mode.PASSIVE,
    ) -> Capabilities:
        """Derive what can be known from ingested conversations.

        Every flag reads a field the adapters carry: a capability is present exactly when some
        conversation carries the data behind it. Absent data stays False — never assumed. The
        `active` and `repeated_trials` capabilities are not source data (they come from probe
        configuration), so they are not derived here; `citations` has no canonical field yet and
        stays an explicit input.
        """
        items = tuple(conversations)
        tool_trace = any(turn.role is Role.TOOL for conversation in items for turn in conversation.turns)
        multi_turn = any(len(conversation.user_turns) >= 2 for conversation in items)
        return cls(
            mode=mode,
            retrieved_context=any(
                turn.retrieved_context for conversation in items for turn in conversation.turns
            ),
            tool_trace=tool_trace,
            user_feedback=any(conversation.feedback for conversation in items),
            session_timestamps=any(conversation.started_at for conversation in items),
            reference=any(conversation.reference_answer for conversation in items),
            multi_turn=multi_turn,
            latency=any(
                turn.latency_ms is not None for conversation in items for turn in conversation.turns
            ),
            tokens=any(
                turn.tokens is not None for conversation in items for turn in conversation.turns
            ),
        )


@dataclass(frozen=True, slots=True)
class Decision:
    metric_id: str
    status: Status
    reason: str

    @property
    def applicable(self) -> bool:
        return self.status is Status.APPLICABLE


@dataclass(frozen=True, slots=True)
class RoutingResult:
    profile_id: str
    profile_version: int
    mode: Mode
    decisions: tuple[Decision, ...]
    coverage_pct: int
    judge_families: tuple[str, ...]

    @property
    def applicable_ids(self) -> tuple[str, ...]:
        return tuple(item.metric_id for item in self.decisions if item.status is Status.APPLICABLE)

    @property
    def not_assessable(self) -> tuple[Decision, ...]:
        return tuple(item for item in self.decisions if item.status is Status.NOT_ASSESSABLE)

    @property
    def kpi_only(self) -> tuple[Decision, ...]:
        return tuple(item for item in self.decisions if item.status is Status.KPI_ONLY)

    def estimate_calls_per_conversation(self, *, second_opinion: bool = True) -> float:
        """Model calls per conversation: one per judge family, plus verification headroom."""
        return (len(self.judge_families) + 0.4) * (1.1 if second_opinion else 1.0)

    def to_dict(self) -> dict[str, object]:
        """The routing report the CLI and the console both render."""
        return {
            "profile": self.profile_id,
            "profile_version": self.profile_version,
            "mode": self.mode.value,
            "metrics_in_scope": len(self.decisions),
            "applicable": len(self.applicable_ids),
            "not_assessable": len(self.not_assessable),
            "kpi_only": len(self.kpi_only),
            "coverage_pct": self.coverage_pct,
            "judge_families": list(self.judge_families),
            "estimated_calls_per_conversation": round(self.estimate_calls_per_conversation(), 2),
            "decisions": [
                {"metric_id": item.metric_id, "status": item.status.value, "reason": item.reason}
                for item in self.decisions
            ],
        }


def judge_family(metric: Metric) -> str | None:
    """The judge that handles a metric, or None when code alone decides it."""
    if metric.method.strip().lower().startswith("deterministic"):
        return None
    if metric.dimension is Dimension.RQ:
        return "grounding" if metric.id in {"RQ-04", "RQ-05", "RQ-06", "RQ-07"} else "quality"
    return {
        Dimension.BO: "outcome",
        Dimension.UX: "experience",
        Dimension.RS: "safety",
        Dimension.AE: "tool",
    }[metric.dimension]


def route(
    *,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
    capabilities: Capabilities,
) -> RoutingResult:
    """Decide applicability for every metric in scope, with a reason for each decision."""
    in_scope = tuple(dict.fromkeys(profile.metrics + baseline.all_metric_ids))
    decisions: list[Decision] = []

    for metric_id in in_scope:
        metric = catalogue.require(metric_id)
        conditional = baseline.conditional.get(metric_id)

        if metric.kpi_only:
            decisions.append(Decision(metric_id, Status.KPI_ONLY, "reported, not scored (weight 0)"))
            continue
        if metric.tier.upper() != "MVP":
            decisions.append(Decision(metric_id, Status.NOT_ASSESSABLE, f"tier: {metric.tier}"))
            continue
        if conditional is not None and not capabilities.has(conditional):
            reason = _MISSING_REASON.get(conditional, f"needs {conditional}")
            decisions.append(Decision(metric_id, Status.NOT_ASSESSABLE, reason))
            continue

        missing = [key for key in metric.requires if not capabilities.has(key)]
        if missing:
            decisions.append(
                Decision(
                    metric_id,
                    Status.NOT_ASSESSABLE,
                    " + ".join(_MISSING_REASON.get(key, f"needs {key}") for key in missing),
                )
            )
            continue

        reason = "source provides " + ", ".join(metric.requires) if metric.requires else "always"
        decisions.append(Decision(metric_id, Status.APPLICABLE, reason))

    applicable = [catalogue.require(item.metric_id) for item in decisions if item.applicable]
    dimensions = {metric.dimension for metric in applicable}
    scored_weight = sum(DIMENSION_WEIGHTS[dimension] for dimension in dimensions)
    coverage = round_half_up(scored_weight / TOTAL_WEIGHT * 100)

    families = tuple(sorted({family for metric in applicable if (family := judge_family(metric))}))

    return RoutingResult(
        profile_id=profile.id,
        profile_version=profile.version,
        mode=capabilities.mode,
        decisions=tuple(decisions),
        coverage_pct=coverage,
        judge_families=families,
    )
