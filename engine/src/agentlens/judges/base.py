"""The judge contract: structured findings, no tools, no arithmetic.

A judge scores one family of metrics for one conversation. It may return a score of null when the
conversation cannot support a judgement, and it must cite the turns it relied on. It never computes a
weight, a dimension score, or a verdict — that is code's job.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from agentlens.domain.evidence import Citation
from agentlens.ingest.mask import MaskedConversation


class JudgeError(RuntimeError):
    """The judge produced output that cannot be trusted: bad JSON, bad ids, bad values."""


class ProviderError(RuntimeError):
    """The model provider failed: no endpoint, timeout, transport error, empty completion."""


@dataclass(frozen=True, slots=True)
class ProviderUsage:
    """A cumulative account of what one provider has done.

    Counts are cumulative for the life of the provider. `evaluate` reports the delta for its own run,
    so a calibration that reuses one provider still gets a per-run figure. `retries` is derived:
    every HTTP attempt beyond the first for a logical call is a retry.
    """

    provider: str
    model: str
    deployment: str
    calls: int = 0
    attempts: int = 0
    failures: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: float | None = None

    @property
    def retries(self) -> int:
        return max(0, self.attempts - self.calls)

    def delta(self, earlier: ProviderUsage) -> ProviderUsage:
        """Return the usage accumulated since an earlier snapshot."""
        cost: float | None = None
        if self.estimated_cost_usd is not None and earlier.estimated_cost_usd is not None:
            cost = self.estimated_cost_usd - earlier.estimated_cost_usd
        return ProviderUsage(
            provider=self.provider,
            model=self.model,
            deployment=self.deployment,
            calls=self.calls - earlier.calls,
            attempts=self.attempts - earlier.attempts,
            failures=self.failures - earlier.failures,
            prompt_tokens=self.prompt_tokens - earlier.prompt_tokens,
            completion_tokens=self.completion_tokens - earlier.completion_tokens,
            latency_ms=self.latency_ms - earlier.latency_ms,
            estimated_cost_usd=cost,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.model,
            "deployment": self.deployment,
            "calls": self.calls,
            "attempts": self.attempts,
            "retries": self.retries,
            "failures": self.failures,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_ms": self.latency_ms,
            "estimated_cost_usd": (
                None if self.estimated_cost_usd is None else round(self.estimated_cost_usd, 6)
            ),
        }


@dataclass(frozen=True, slots=True)
class Finding:
    """One metric's judgement for one conversation."""

    metric_id: str
    raw: int | None
    confidence: float
    rationale: str
    citations: tuple[Citation, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.raw is not None and not 0 <= self.raw <= 4:
            raise ValueError(f"{self.metric_id}: score must be 0-4 or None, got {self.raw}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"{self.metric_id}: confidence must be 0-1, got {self.confidence}")
        if not self.rationale.strip():
            raise ValueError(f"{self.metric_id}: rationale is required")


class ModelProvider(Protocol):
    """A text completion provider. Real and fake implementations share this shape."""

    name: str

    def complete(self, *, system: str, prompt: str) -> str:
        """Return the model's text response."""
        ...  # pragma: no cover - protocol definition

    def usage(self) -> ProviderUsage:  # pragma: no cover - protocol definition
        """Return a cumulative snapshot; `evaluate` turns it into a per-run delta."""
        ...


class Judge(Protocol):
    """A panel member that handles one family of metrics."""

    family: str
    name: str
    metric_ids: tuple[str, ...]

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        """Return one finding per metric in `metric_ids`, in the same order."""
        ...  # pragma: no cover - protocol definition


__all__ = [
    "Finding",
    "Judge",
    "JudgeError",
    "ModelProvider",
    "ProviderError",
    "ProviderUsage",
]
