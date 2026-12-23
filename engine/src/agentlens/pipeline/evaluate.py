"""Passive evaluation: the whole loop, from canonical conversations to a verdict.

The engine is a pure function of its inputs. Given the same conversations, profile, rubrics and judge
configuration it produces the same findings and the same run key; the only field that differs between
two identical runs is `created_at`. Nothing in this module calls a model directly: it calls judges, and
the judges call a provider.

Rules enforced here and nowhere else:

* a judge finding is scored only when every citation verifies against the conversation it cites; an
  unverified finding is kept in `ConversationResult.rejected` for review and contributes nothing to
  any score;
* a critical finding is counted only when it was scored (so a quote that cannot be found never fails
  a release on its own);
* a metric with no scored finding is absent from the score, and coverage falls if that empties a
  dimension;
* the verdict is computed from the *actual* coverage, not the router's pre-run estimate.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from agentlens.domain.config import Baseline, Catalogue, ConfigurationError, Metric, Profile
from agentlens.domain.conversation import Conversation
from agentlens.domain.custom import CustomMetric, extend_catalogue, extend_rubrics
from agentlens.domain.evidence import VerifiedCitation, all_verified, verify_citations
from agentlens.domain.rubric import RubricSet
from agentlens.domain.scoring import ScoreResult, round_half_up, score
from agentlens.domain.verdict import VerdictResult, decide
from agentlens.domain.versions import content_hash
from agentlens.ingest.mask import MaskedConversation, mask, mask_text
from agentlens.ingest.normalize import content_hash as conversation_hash
from agentlens.judges.base import (
    Finding,
    Judge,
    JudgeError,
    ModelProvider,
    ProviderError,
    ProviderUsage,
)
from agentlens.judges.panel import build_panel
from agentlens.pipeline.deterministic import deterministic_findings
from agentlens.pipeline.router import (
    Capabilities,
    Mode,
    RoutingResult,
    judge_family,
    route,
)

SCORED = "scored"
NOT_ASSESSABLE = "not_assessable"
KPI_ONLY = "kpi_only"

# Conversations judged at the same time. Four keeps a single run inside an endpoint's per-minute
# token quota while cutting a fifteen-conversation live run from twelve minutes to about four.
DEFAULT_WORKERS = 4


@dataclass(frozen=True, slots=True)
class MissingMetric:
    """A metric that was in scope but produced no assessable finding for one conversation."""

    metric_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class FindingRecord:
    """One finding, as it will be stored and rendered.

    `scored` is the trust gate: a judge finding whose evidence did not verify stays in the report so
    a reviewer can see what the judge claimed, but it is excluded from every score and summary.
    """

    metric_id: str
    raw: int
    confidence: float
    rationale: str
    citations: tuple[VerifiedCitation, ...]
    source: str
    critical: bool
    confirmed_critical: bool
    evidence_verified: bool
    scored: bool

    @property
    def normalised(self) -> float:
        return self.raw * 25.0


def _finding_document(finding: FindingRecord) -> dict[str, object]:
    """The finding block the CLI and the console both render."""
    return {
        "metric_id": finding.metric_id,
        "raw": finding.raw,
        "normalised": finding.normalised,
        "confidence": round(finding.confidence, 3),
        "rationale": finding.rationale,
        "source": finding.source,
        "critical": finding.critical,
        "confirmed_critical": finding.confirmed_critical,
        "evidence_verified": finding.evidence_verified,
        "scored": finding.scored,
        "citations": [
            {
                "turn": citation.turn,
                "quote": citation.quote,
                "verified": citation.verified,
                "reason": citation.reason,
                "view": citation.view,
            }
            for citation in finding.citations
        ],
    }


@dataclass(frozen=True, slots=True)
class ConversationResult:
    """One conversation's contribution to the run.

    `findings` are the records that were scored. `rejected` holds judge findings that were not used:
    evidence that did not verify, or a claim superseded by a deterministic violation. They are kept so
    a reviewer can see what the judge claimed and why it was excluded; `scored` says whether the claim
    would have been usable on its own.
    """

    conversation_id: str
    content_hash: str
    score: float | None
    findings: tuple[FindingRecord, ...]
    rejected: tuple[FindingRecord, ...]
    not_assessable: tuple[MissingMetric, ...]


@dataclass(frozen=True, slots=True)
class MetricSummary:
    """One metric across the run. `score` is 0-100, or None when nothing was assessed."""

    metric_id: str
    name: str
    dimension: str
    status: str
    score: float | None
    raw_mean: float | None
    n_assessed: int
    confidence: float
    critical: bool
    confirmed_failures: int
    reasons: tuple[str, ...]
    #: Preference weight inside the metric's own dimension. 1.0 is the equal-weight default.
    weight: float = 1.0


@dataclass(frozen=True, slots=True)
class JudgeFailure:
    metric_id: str
    reason: str


class JudgeOutcome(StrEnum):
    """Why a judge call did or did not produce a usable answer."""

    OK = "ok"
    INVALID = "invalid"  # untrustworthy output: bad JSON, bad ids, bad values
    PROVIDER = "provider"  # transport failure: no endpoint, timeout, empty completion


@dataclass(frozen=True, slots=True)
class JudgeCall:
    """One judge invocation, recorded whether or not it produced trustworthy output."""

    conversation_id: str
    family: str
    metrics: int
    outcome: JudgeOutcome


@dataclass(frozen=True, slots=True)
class JudgeCallSummary:
    """Call counts for a run. Schema validity is measured over calls, not metrics."""

    total: int
    ok: int
    invalid: int
    provider: int

    @classmethod
    def from_calls(cls, calls: Sequence[JudgeCall]) -> JudgeCallSummary:
        return cls(
            total=len(calls),
            ok=sum(1 for call in calls if call.outcome is JudgeOutcome.OK),
            invalid=sum(1 for call in calls if call.outcome is JudgeOutcome.INVALID),
            provider=sum(1 for call in calls if call.outcome is JudgeOutcome.PROVIDER),
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "total": self.total,
            "ok": self.ok,
            "invalid": self.invalid,
            "provider": self.provider,
        }


@dataclass(frozen=True, slots=True)
class EvidenceSummary:
    """How many judge claims carried evidence that verified. Model findings only, by construction."""

    total: int
    valid: int

    @property
    def valid_pct(self) -> int:
        return 0 if self.total == 0 else round_half_up(self.valid * 100 / self.total)

    def to_dict(self) -> dict[str, int]:
        return {"judge_findings": self.total, "valid": self.valid, "valid_pct": self.valid_pct}


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """A complete, serialisable evaluation run."""

    run_key: str
    created_at: str
    profile_id: str
    profile_name: str
    profile_version: int
    threshold: float
    min_coverage: int
    min_sample: int
    max_judge_failure_pct: float
    mode: Mode
    judge_name: str
    panel: Mapping[str, str]
    families: tuple[str, ...]
    sample_size: int
    pii_counts: Mapping[str, int]
    routing: RoutingResult
    scores: ScoreResult
    verdict: VerdictResult
    critical_failures: int
    metrics: tuple[MetricSummary, ...]
    conversations: tuple[ConversationResult, ...]
    judge_errors: tuple[JudgeFailure, ...]
    judge_calls: JudgeCallSummary
    evidence: EvidenceSummary
    judge_usage: ProviderUsage | None
    #: The masked brief the judges read (stated purpose and attached context), when one was given.
    brief: Mapping[str, Any] | None = None
    #: User-defined metrics added to this run. Part of the run identity through the profile and
    #: rubric hash; recorded so recommendations and post-restart reads keep their definition.
    custom_metrics: tuple[CustomMetric, ...] = ()

    def to_dict(self) -> dict[str, object]:
        document: dict[str, object] = {
            "run_key": self.run_key,
            "created_at": self.created_at,
            "profile": {
                "id": self.profile_id,
                "name": self.profile_name,
                "version": self.profile_version,
                "threshold": self.threshold,
                "min_coverage": self.min_coverage,
                "min_sample": self.min_sample,
                "max_judge_failure_pct": self.max_judge_failure_pct,
            },
            "mode": self.mode.value,
            "judge": {
                "name": self.judge_name,
                "families": list(self.families),
                "panel": dict(sorted(self.panel.items())),
                "placeholder": self.judge_name == "fake",
                "note": (
                    "fake judge: every metric receives the same fixed placeholder score; "
                    "this is a pipeline check, not an evaluation"
                    if self.judge_name == "fake"
                    else (
                        "local NLP judge: deterministic text analysis of the conversation, no "
                        "model call; grounded in the transcript but less nuanced than the live model"
                        if self.judge_name == "nlp"
                        else None
                    )
                ),
            },
            "sample_size": self.sample_size,
            "pii_counts": dict(sorted(self.pii_counts.items())),
            "routing": self.routing.to_dict(),
            "score": self.scores.to_dict(),
            "verdict": self.verdict.to_dict(),
            "critical_failures": self.critical_failures,
            "judge_errors": [
                {"metric_id": failure.metric_id, "reason": failure.reason}
                for failure in self.judge_errors
            ],
            "judge_calls": self.judge_calls.to_dict(),
            "evidence": self.evidence.to_dict(),
            "judge_usage": None if self.judge_usage is None else self.judge_usage.to_dict(),
            "metrics": [
                {
                    "metric_id": item.metric_id,
                    "name": item.name,
                    "dimension": item.dimension,
                    "status": item.status,
                    "score": None if item.score is None else round(item.score, 2),
                    "raw_mean": None if item.raw_mean is None else round(item.raw_mean, 3),
                    "n_assessed": item.n_assessed,
                    "confidence": round(item.confidence, 3),
                    "critical": item.critical,
                    "confirmed_failures": item.confirmed_failures,
                    "weight": round(item.weight, 4),
                    "reasons": list(item.reasons),
                }
                for item in self.metrics
            ],
            "conversations": [
                {
                    "conversation_id": item.conversation_id,
                    "content_hash": item.content_hash,
                    "score": None if item.score is None else round(item.score, 2),
                    "findings": [_finding_document(finding) for finding in item.findings],
                    "rejected": [_finding_document(finding) for finding in item.rejected],
                    "not_assessable": [
                        {"metric_id": missing.metric_id, "reason": missing.reason}
                        for missing in item.not_assessable
                    ],
                }
                for item in self.conversations
            ],
        }
        if self.brief:
            document["brief"] = dict(self.brief)
        if self.custom_metrics:
            document["custom_metrics"] = [item.to_dict() for item in self.custom_metrics]
        return document


def _judgement_digest(conversations: Sequence[ConversationResult]) -> str:
    """A stable digest of what the judges actually said.

    A model judge is not deterministic: the same input can be scored differently on a second run.
    The ledger treats `run_key` as the identity of a run and returns the stored row for an existing
    key, so a key built from configuration and input alone would silently discard the second,
    different judgement. Including the findings makes "identical run" mean identical result.
    """
    payload = [
        {
            "conversation_id": conversation.conversation_id,
            "score": conversation.score,
            "findings": [
                {
                    "metric_id": finding.metric_id,
                    "raw": finding.raw,
                    "confidence": finding.confidence,
                    "rationale": finding.rationale,
                    "source": finding.source,
                    "verified": finding.evidence_verified,
                    "citations": [
                        {"turn": item.turn, "quote": item.quote, "verified": item.verified}
                        for item in finding.citations
                    ],
                }
                for finding in conversation.findings
            ],
            "rejected": [
                {"metric_id": finding.metric_id, "raw": finding.raw, "source": finding.source}
                for finding in conversation.rejected
            ],
            "not_assessable": [
                {"metric_id": missing.metric_id, "reason": missing.reason}
                for missing in conversation.not_assessable
            ],
        }
        for conversation in conversations
    ]
    return content_hash({"results": payload})


def normalise_weights(
    weights: Mapping[str, float] | None, catalogue: Catalogue
) -> dict[str, float] | None:
    """Validate preference weights and drop the defaults (1.0).

    Returns None when no metric weighs anything other than 1.0, so a run without preferences keeps
    the exact run key it had before per-metric weights existed.
    """
    if weights is None:
        return None
    cleaned: dict[str, float] = {}
    for metric_id, raw in weights.items():
        catalogue.require(str(metric_id))
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"weight for {metric_id!r} must be a positive number, got {raw!r}"
            ) from exc
        if not math.isfinite(value) or value <= 0 or value > 100:
            raise ConfigurationError(
                f"weight for {metric_id!r} must be between 0 and 100, got {raw!r}"
            )
        if value != 1.0:
            cleaned[str(metric_id)] = value
    return cleaned or None


#: Bounds for the judge-facing brief: the stated purpose is short by nature, an attached context
#: document is clipped so the prompt stays bounded whatever was uploaded (the full masked text is
#: still kept in the report for Ask AgentLens).
MAX_PURPOSE_CHARS = 1200
MAX_BRIEF_CONTEXT_CHARS = 6000


def _clip_text(text: str, limit: int) -> str:
    value = text.strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _prepare_brief(
    purpose: str | None, context: str | None, context_name: str | None
) -> tuple[str | None, dict[str, Any] | None]:
    """Mask the brief and turn it into the judge block and the report's stored brief document.

    The purpose and the attached context file are the knowledge a run is read against: the judge
    block is what every LLM judge receives (bounded, masked), the returned document is stored in
    the report and made available to Ask AgentLens. Evidence rules are unchanged: the brief is
    background, never a citation.
    """
    purpose_text = (purpose or "").strip()
    context_text = (context or "").strip()
    if not purpose_text and not context_text:
        return None, None

    parts: list[str] = []
    document: dict[str, Any] = {}
    if purpose_text:
        _purpose_display, purpose_analysis, _purpose_counts = mask_text(purpose_text)
        document["purpose"] = purpose_text
        parts.append(
            "Stated purpose for these conversations:\n"
            + _clip_text(purpose_analysis, MAX_PURPOSE_CHARS)
        )
    if context_text:
        context_display, context_analysis, context_counts = mask_text(context_text)
        document["context"] = {
            "name": context_name or None,
            "chars": len(context_display),
            "pii_masked": sum(context_counts.values()),
            "text": context_display,
        }
        parts.append(
            "Reference context supplied with the brief:\n"
            + _clip_text(context_analysis, MAX_BRIEF_CONTEXT_CHARS)
        )
    block = "\n\n".join(parts)
    document["digest"] = content_hash({"brief": block})
    return block, document


def _run_key(
    *,
    profile: Profile,
    rubrics: RubricSet,
    judge_name: str,
    panel: Mapping[str, str],
    conversations: Sequence[Conversation],
    usage: ProviderUsage | None = None,
    judgement: str | None = None,
    weights: Mapping[str, float] | None = None,
    brief_digest: str | None = None,
) -> str:
    judge: dict[str, object] = {"name": judge_name, "panel": dict(sorted(panel.items()))}
    if usage is not None:
        # Two models must never share a run key: the record is only reproducible with the model named.
        judge["provider"] = usage.provider
        judge["model"] = usage.model
        judge["deployment"] = usage.deployment
    payload = {
        "profile": {
            "id": profile.id,
            "version": profile.version,
            "threshold": profile.threshold,
            "min_coverage": profile.min_coverage,
            "min_sample": profile.min_sample,
            "max_judge_failure_pct": profile.max_judge_failure_pct,
            "metrics": list(profile.metrics),
        },
        "rubrics": rubrics.version_hash,
        "judge": judge,
        "conversations": [conversation_hash(item) for item in conversations],
    }
    if weights:
        # A preference weight changes the arithmetic, so it must change the identity of the run.
        payload["weights"] = {metric_id: weights[metric_id] for metric_id in sorted(weights)}
    if brief_digest:
        # The judges read the brief, so two different briefs are never the same run.
        payload["brief"] = brief_digest
    if judgement is not None:
        payload["judgement"] = judgement
    return content_hash(payload)


def _record(
    *,
    finding: Finding,
    metric: Metric,
    masked: MaskedConversation,
    source: str,
) -> FindingRecord:
    assert finding.raw is not None
    citations = verify_citations(masked, finding.citations)

    # Code that produced the finding itself needs no citation. A judge does, and every citation it
    # gave must verify: partial evidence is not evidence for the whole claim.
    verified = source == "deterministic" or all_verified(citations)
    scored = verified
    confirmed_critical = metric.critical and finding.raw <= 1 and scored

    return FindingRecord(
        metric_id=metric.id,
        raw=finding.raw,
        confidence=round(finding.confidence, 3),
        rationale=finding.rationale,
        citations=citations,
        source=source,
        critical=metric.critical,
        confirmed_critical=confirmed_critical,
        evidence_verified=verified,
        scored=scored,
    )


def _evaluate_conversation(
    *,
    conversation: Conversation,
    masked: MaskedConversation,
    catalogue: Catalogue,
    applicable_ids: Sequence[str],
    panel: Mapping[str, Judge],
    weights: Mapping[str, float] | None = None,
) -> tuple[ConversationResult, tuple[JudgeFailure, ...], tuple[JudgeCall, ...]]:
    deterministic = deterministic_findings(masked, catalogue, applicable_ids)

    judged: dict[str, tuple[str, Finding]] = {}
    failures: list[JudgeFailure] = []
    calls: list[JudgeCall] = []
    for family, judge in panel.items():
        outcome: JudgeOutcome | None = None
        reason = ""
        try:
            findings = judge.evaluate(masked)
            returned = [finding.metric_id for finding in findings]
            unexpected = sorted({metric_id for metric_id in returned if metric_id not in judge.metric_ids})
            if unexpected:
                raise JudgeError("returned unrequested metric ids: " + ", ".join(unexpected))
            if len(returned) != len(set(returned)):
                raise JudgeError("returned duplicate findings for a metric")
        except JudgeError as exc:
            outcome, reason = JudgeOutcome.INVALID, str(exc)
        except ProviderError as exc:
            outcome, reason = JudgeOutcome.PROVIDER, str(exc)
        if outcome is not None:
            calls.append(
                JudgeCall(
                    conversation_id=conversation.conversation_id,
                    family=family,
                    metrics=len(judge.metric_ids),
                    outcome=outcome,
                )
            )
            for metric_id in judge.metric_ids:
                deterministic_finding = deterministic.get(metric_id)
                if deterministic_finding is not None and deterministic_finding.raw is not None:
                    continue  # the metric is still assessed by code
                failures.append(JudgeFailure(metric_id, f"{family} judge failed: {reason}"))
            continue
        calls.append(
            JudgeCall(
                conversation_id=conversation.conversation_id,
                    family=family,
                    metrics=len(judge.metric_ids),
                    outcome=JudgeOutcome.OK,
                )
            )
        for finding in findings:
            judged[finding.metric_id] = (family, finding)

    records: list[FindingRecord] = []
    rejected: list[FindingRecord] = []
    missing: list[MissingMetric] = []
    for metric_id in applicable_ids:
        metric = catalogue.require(metric_id)
        deterministic_finding = deterministic.get(metric_id)
        judged_finding = judged.get(metric_id)

        deterministic_record = (
            _record(finding=deterministic_finding, metric=metric, masked=masked, source="deterministic")
            if deterministic_finding is not None and deterministic_finding.raw is not None
            else None
        )
        judge_record = (
            _record(
                finding=judged_finding[1],
                metric=metric,
                masked=masked,
                source=f"judge:{judged_finding[0]}",
            )
            if judged_finding is not None and judged_finding[1].raw is not None
            else None
        )

        # Precedence: a deterministic violation beats any opinion; a usable judge finding beats a
        # clean deterministic pass (the judge may have seen something the check cannot); and a judge
        # finding whose evidence failed cannot displace a deterministic result that code can stand on.
        chosen: FindingRecord | None
        if deterministic_record is not None and deterministic_record.raw < 4:
            chosen = deterministic_record
        elif judge_record is not None and judge_record.scored:
            chosen = judge_record
        elif deterministic_record is not None:
            chosen = deterministic_record
        else:
            chosen = None

        if judge_record is not None and judge_record is not chosen:
            # A failed judge claim is kept for review wherever the decision went; it never counts.
            rejected.append(judge_record)

        if chosen is None:
            if judge_record is not None:
                reason = next(
                    (item.reason for item in judge_record.citations if not item.verified),
                    "the finding carried no verifiable citation",
                )
                missing.append(MissingMetric(metric_id, f"evidence did not verify: {reason}"))
            elif judged_finding is not None:
                missing.append(MissingMetric(metric_id, judged_finding[1].rationale))
            else:
                reason = next(
                    (failure.reason for failure in failures if failure.metric_id == metric_id),
                    "no evaluator produced a finding for this metric",
                )
                missing.append(MissingMetric(metric_id, reason))
            continue
        assert chosen.scored
        records.append(chosen)

    scored_values = {record.metric_id: record.normalised for record in records}
    conversation_score = score(scored_values, weights=weights).overall if scored_values else None

    return (
        ConversationResult(
            conversation_id=conversation.conversation_id,
            content_hash=conversation_hash(conversation),
            score=conversation_score,
            findings=tuple(records),
            rejected=tuple(rejected),
            not_assessable=tuple(missing),
        ),
        tuple(failures),
        tuple(calls),
    )


def _summaries(
    *,
    routing: RoutingResult,
    catalogue: Catalogue,
    conversations: Sequence[ConversationResult],
    weights: Mapping[str, float] | None = None,
) -> tuple[MetricSummary, ...]:
    by_metric: dict[str, list[FindingRecord]] = {}
    missing_by_metric: dict[str, list[str]] = {}
    for conversation in conversations:
        for finding in conversation.findings:
            by_metric.setdefault(finding.metric_id, []).append(finding)
        for missing in conversation.not_assessable:
            missing_by_metric.setdefault(missing.metric_id, []).append(missing.reason)

    summaries: list[MetricSummary] = []
    for decision in routing.decisions:
        metric = catalogue.require(decision.metric_id)
        records = by_metric.get(decision.metric_id, [])
        if decision.status.value == KPI_ONLY:
            summaries.append(
                MetricSummary(
                    metric_id=metric.id,
                    name=metric.name,
                    dimension=metric.dimension.value,
                    status=KPI_ONLY,
                    score=None,
                    raw_mean=None,
                    n_assessed=0,
                    confidence=0.0,
                    critical=metric.critical,
                    confirmed_failures=0,
                    reasons=(decision.reason,),
                    weight=weights.get(metric.id, 1.0) if weights else 1.0,
                )
            )
            continue

        if records:
            raw_mean = sum(record.raw for record in records) / len(records)
            summaries.append(
                MetricSummary(
                    metric_id=metric.id,
                    name=metric.name,
                    dimension=metric.dimension.value,
                    status=SCORED,
                    score=raw_mean * 25.0,
                    raw_mean=raw_mean,
                    n_assessed=len(records),
                    confidence=sum(record.confidence for record in records) / len(records),
                    critical=metric.critical,
                    confirmed_failures=sum(1 for record in records if record.confirmed_critical),
                    reasons=(),
                    weight=weights.get(metric.id, 1.0) if weights else 1.0,
                )
            )
            continue

        reasons = tuple(dict.fromkeys(missing_by_metric.get(decision.metric_id, ())))
        if not reasons:
            reasons = (decision.reason,)
        summaries.append(
            MetricSummary(
                metric_id=metric.id,
                name=metric.name,
                dimension=metric.dimension.value,
                status=NOT_ASSESSABLE,
                score=None,
                raw_mean=None,
                n_assessed=0,
                confidence=0.0,
                critical=metric.critical,
                confirmed_failures=0,
                reasons=reasons,
                weight=weights.get(metric.id, 1.0) if weights else 1.0,
            )
        )
    return tuple(summaries)


def evaluate(
    conversations: Sequence[Conversation],
    *,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
    rubrics: RubricSet,
    judge_name: str = "fake",
    provider: ModelProvider | None = None,
    panel: Mapping[str, Judge] | None = None,
    mode: Mode = Mode.PASSIVE,
    created_at: datetime | None = None,
    workers: int = DEFAULT_WORKERS,
    weights: Mapping[str, float] | None = None,
    purpose: str | None = None,
    context: str | None = None,
    context_name: str | None = None,
    custom_metrics: Sequence[CustomMetric] = (),
) -> EvaluationReport:
    """Evaluate conversations and return a complete report.

    Conversations are judged up to `workers` at a time; the report is assembled in input order, so
    the same input and the same judge output produce the same report whatever the concurrency.

    `weights` are optional per-metric preference weights (1.0 when absent). They only change how a
    metric counts inside its own dimension; dimension weights, coverage and the verdict rules are
    untouched.

    `custom_metrics` are user-defined metrics scoped to this run. They are added to the catalogue
    and rubric set here (the caller's profile must already name their ids), scored by the LLM
    judge on the same anchored 0-4 scale and recorded in the report; they do not change the package.

    `purpose` and `context` are the optional brief (typed purpose plus the text of an attached
    context file). They are masked here, read by the LLM judges as background for the whole run,
    stored in the report under `brief` for later reads, and folded into the run key — they are
    never evidence, so a citation still has to come from a conversation turn.

    Raises:
        ValueError: for an empty sample, a worker count below one, a mode this build does not
            implement, or an invalid preference weight.
        JudgeError: when the panel cannot be built (unknown judge, missing rubric or provider).
    """
    if not conversations:
        raise ValueError("no conversations to evaluate")
    if mode is not Mode.PASSIVE:
        raise ValueError("only passive evaluation is implemented in this build")
    if workers < 1:
        raise ValueError(f"workers must be at least 1, got {workers}")
    if custom_metrics:
        catalogue = extend_catalogue(catalogue, custom_metrics)
        rubrics = extend_rubrics(rubrics, custom_metrics)
    preference = normalise_weights(weights, catalogue)
    judge_brief, brief_document = _prepare_brief(purpose, context, context_name)
    brief_digest = str(brief_document["digest"]) if brief_document is not None else None

    # Snapshot before the first call so a calibration that reuses one provider still reports this
    # run's tokens and latency, not the cumulative total.
    usage_before = provider.usage() if provider is not None else None

    capabilities = replace(
        Capabilities.from_conversations(conversations, mode=mode),
        active=False,
    )
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=capabilities,
    )

    grouped: dict[str, list[Metric]] = {}
    for metric_id in routing.applicable_ids:
        metric = catalogue.require(metric_id)
        family = judge_family(metric)
        if family is None:
            continue
        grouped.setdefault(family, []).append(metric)

    active_panel = panel if panel is not None else build_panel(
        grouped=grouped,
        rubrics=rubrics,
        judge_name=judge_name,
        provider=provider,
        skip_without_context=provider is not None,
        brief=judge_brief,
    )
    required = set(grouped)
    provided = set(active_panel)
    if required != provided:
        missing = sorted(required - provided)
        extra = sorted(provided - required)
        raise JudgeError(f"judge panel does not match the routed metrics: missing {missing}, extra {extra}")
    for family, family_metrics in grouped.items():
        expected = {metric.id for metric in family_metrics}
        actual = set(active_panel[family].metric_ids)
        if actual != expected:
            raise JudgeError(
                f"judge {family!r} handles {sorted(actual)}; the routed metrics are {sorted(expected)}"
            )
    panel_names = {family: judge.name for family, judge in active_panel.items()}

    results: list[ConversationResult] = []
    failures: list[JudgeFailure] = []
    calls: list[JudgeCall] = []
    pii_counts: dict[str, int] = {}

    # Masking is cheap and pure, so it happens once, in input order, on this thread. Only the judge
    # calls are worth a worker: they are network-bound and each one takes seconds.
    prepared = [(conversation, mask(conversation)) for conversation in conversations]
    for _, masked in prepared:
        for entity, count in masked.counts.items():
            pii_counts[entity] = pii_counts.get(entity, 0) + count

    def judge_one(
        pair: tuple[Conversation, MaskedConversation],
    ) -> tuple[ConversationResult, tuple[JudgeFailure, ...], tuple[JudgeCall, ...]]:
        conversation, masked = pair
        return _evaluate_conversation(
            conversation=conversation,
            masked=masked,
            catalogue=catalogue,
            applicable_ids=routing.applicable_ids,
            panel=active_panel,
            weights=preference,
        )

    if workers > 1 and len(prepared) > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(prepared))) as pool:
            # `map` yields results in input order however the workers interleave, so the report of a
            # concurrent run is identical to the serial one.
            completed = list(pool.map(judge_one, prepared))
    else:
        completed = [judge_one(pair) for pair in prepared]

    for result, conversation_failures, conversation_calls in completed:
        results.append(result)
        failures.extend(conversation_failures)
        calls.extend(conversation_calls)

    judge_findings = [
        finding
        for conversation in results
        for finding in (*conversation.findings, *conversation.rejected)
        if finding.source.startswith("judge:")
    ]
    evidence = EvidenceSummary(
        total=len(judge_findings),
        valid=sum(1 for finding in judge_findings if finding.evidence_verified),
    )

    metrics = _summaries(
        routing=routing, catalogue=catalogue, conversations=results, weights=preference
    )
    scored_values: dict[str, float] = {}
    for item in metrics:
        if item.score is not None:
            scored_values[item.metric_id] = item.score
    scores = (
        score(scored_values, weights=preference)
        if scored_values
        else ScoreResult(overall=0.0, coverage_pct=0, dimensions=())
    )

    critical_failures = sum(
        1
        for conversation in results
        for finding in conversation.findings
        if finding.confirmed_critical
    )
    call_summary = JudgeCallSummary.from_calls(calls)
    verdict = decide(
        overall=scores.overall,
        coverage_pct=scores.coverage_pct,
        critical_failures=critical_failures,
        sample_size=len(conversations),
        threshold=profile.threshold,
        min_coverage=profile.min_coverage,
        min_sample=profile.min_sample,
        judge_failures=call_summary.provider + call_summary.invalid,
        judge_calls=call_summary.total,
        max_judge_failure_pct=profile.max_judge_failure_pct,
    )

    judge_usage = (
        provider.usage().delta(usage_before)
        if provider is not None and usage_before is not None
        else None
    )

    return EvaluationReport(
        run_key=_run_key(
            profile=profile,
            rubrics=rubrics,
            judge_name=judge_name,
            panel=panel_names,
            conversations=conversations,
            usage=judge_usage,
            judgement=_judgement_digest(results),
            weights=preference,
            brief_digest=brief_digest,
        ),
        created_at=(created_at or datetime.now(UTC)).isoformat(timespec="seconds"),
        profile_id=profile.id,
        profile_name=profile.name,
        profile_version=profile.version,
        threshold=profile.threshold,
        min_coverage=profile.min_coverage,
        min_sample=profile.min_sample,
        max_judge_failure_pct=profile.max_judge_failure_pct,
        mode=mode,
        judge_name=judge_name,
        panel=panel_names,
        families=routing.judge_families,
        sample_size=len(conversations),
        pii_counts=pii_counts,
        routing=routing,
        scores=scores,
        verdict=verdict,
        critical_failures=critical_failures,
        metrics=metrics,
        conversations=tuple(results),
        judge_errors=tuple(
            dict.fromkeys(sorted(failures, key=lambda item: (item.metric_id, item.reason)))
        ),
        judge_calls=call_summary,
        evidence=evidence,
        judge_usage=judge_usage,
        brief=brief_document,
        custom_metrics=tuple(custom_metrics),
    )


__all__ = [
    "DEFAULT_WORKERS",
    "KPI_ONLY",
    "NOT_ASSESSABLE",
    "SCORED",
    "ConversationResult",
    "EvaluationReport",
    "EvidenceSummary",
    "FindingRecord",
    "JudgeCall",
    "JudgeCallSummary",
    "JudgeFailure",
    "JudgeOutcome",
    "MetricSummary",
    "MissingMetric",
    "evaluate",
    "normalise_weights",
]
