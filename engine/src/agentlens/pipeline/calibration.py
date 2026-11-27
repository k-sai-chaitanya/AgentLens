"""Calibration: does the judge rank conversations the way a person does?

The run answers four questions and refuses to answer a fifth:

* per metric, how often the engine and the human gave the same score, or were one point apart;
* quadratic-weighted Cohen's kappa for every scored pair, and separately for the pairs a model judged —
  the judge-only number is what the gate uses, because a deterministic check agreeing with a person
  says nothing about the judge;
* how much of the judge output was usable at all: evidence-valid findings and usable calls;
* how much the overall score moves when the same input is judged again (run-to-run SD);
* whether any of this clears a release bar. That answer is only given when a target is configured
  *and* the labels are human. A target is a product decision, not something this module can invent,
  and synthetic labels are a harness check, not evidence about a judge (ADR 0005).
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from agentlens.domain.agreement import Agreement, agreement
from agentlens.domain.config import Baseline, Catalogue, ConfigurationError, Profile
from agentlens.domain.conversation import Conversation
from agentlens.domain.labels import LabelledSet
from agentlens.domain.rubric import RubricSet
from agentlens.ingest.normalize import content_hash as conversation_hash
from agentlens.judges.base import Judge, ModelProvider
from agentlens.pipeline.evaluate import EvaluationReport, JudgeCallSummary, evaluate
from agentlens.pipeline.router import Mode

GATE_NOT_REQUESTED = "not_requested"
GATE_PASSED = "passed"
GATE_FAILED = "failed"
GATE_REFUSED = "refused"
GATE_INSUFFICIENT = "insufficient"

DEFAULT_RUNS = 3
DEFAULT_MIN_PAIRS = 30


@dataclass(frozen=True, slots=True)
class MetricCalibration:
    """Agreement for one metric, plus where its labels went.

    `agreement` covers every scored pair, whether a model or a deterministic check produced the
    score. `judge_agreement` covers only the model-sourced pairs, which is the number the gate uses:
    a code check agreeing with a person says nothing about the judge.
    """

    metric_id: str
    name: str
    dimension: str
    labelled: int
    assessed: int
    judge_assessed: int
    code_assessed: int
    out_of_scope: int
    unassessable: int
    unmatched: int
    agreement: Agreement
    judge_agreement: Agreement

    def to_dict(self) -> dict[str, object]:
        return {
            "metric_id": self.metric_id,
            "name": self.name,
            "dimension": self.dimension,
            "labelled": self.labelled,
            "assessed": self.assessed,
            "judge_assessed": self.judge_assessed,
            "code_assessed": self.code_assessed,
            "out_of_scope": self.out_of_scope,
            "unassessable": self.unassessable,
            "unmatched": self.unmatched,
            "agreement": self.agreement.to_dict(),
            "judge_agreement": self.judge_agreement.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    """The whole calibration result, serialisable for a gate and readable by a person."""

    set_name: str
    set_version: int
    provenance: str
    notes: str
    profile_id: str
    profile_version: int
    rubric_hash: str
    judge_name: str
    runs: int
    conversations_in_run: int
    conversations_labelled: int
    conversations_matched: int
    content_hashes: Mapping[str, str]
    ratings_total: int
    pairs_assessed: int
    pairs_judge: int
    pairs_code: int
    pairs_out_of_scope: int
    pairs_unassessable: int
    unmatched_ratings: int
    agreement: Agreement
    judge_agreement: Agreement
    metrics: tuple[MetricCalibration, ...]
    judged_findings: int
    evidence_valid: int
    judge_calls: JudgeCallSummary
    run_overalls: tuple[float, ...]
    overall_mean: float
    overall_sd: float | None
    overall_range: float
    target_kappa: float | None
    min_pairs: int
    gate: str
    gate_reason: str
    unmatched_labels: tuple[str, ...]
    unlabelled_conversations: tuple[str, ...]

    @property
    def evidence_valid_pct(self) -> float | None:
        return None if not self.judged_findings else 100.0 * self.evidence_valid / self.judged_findings

    @property
    def schema_valid_pct(self) -> float | None:
        """Share of calls that returned parseable output; provider failures are counted separately."""
        judged = self.judge_calls.ok + self.judge_calls.invalid
        return None if not judged else 100.0 * self.judge_calls.ok / judged

    @property
    def usable_call_pct(self) -> float | None:
        """Share of every attempted call that produced usable output, provider failures included."""
        return None if not self.judge_calls.total else 100.0 * self.judge_calls.ok / self.judge_calls.total

    def to_dict(self) -> dict[str, object]:
        return {
            "set": {
                "name": self.set_name,
                "version": self.set_version,
                "provenance": self.provenance,
                "notes": self.notes,
            },
            "profile": {"id": self.profile_id, "version": self.profile_version},
            "rubrics": self.rubric_hash,
            "judge": self.judge_name,
            "runs": self.runs,
            "conversations": {
                "in_run": self.conversations_in_run,
                "labelled": self.conversations_labelled,
                "matched": self.conversations_matched,
                "unlabelled": list(self.unlabelled_conversations),
                "unmatched_labels": list(self.unmatched_labels),
                "hashes": dict(sorted(self.content_hashes.items())),
            },
            "pairs": {
                "ratings": self.ratings_total,
                "assessed": self.pairs_assessed,
                "judge": self.pairs_judge,
                "code": self.pairs_code,
                "out_of_scope": self.pairs_out_of_scope,
                "unassessable": self.pairs_unassessable,
                "unmatched": self.unmatched_ratings,
            },
            "agreement": self.agreement.to_dict(),
            "judge_agreement": self.judge_agreement.to_dict(),
            "evidence": {
                "judged_findings": self.judged_findings,
                "verified": self.evidence_valid,
                "verified_pct": (
                    None if self.evidence_valid_pct is None else round(self.evidence_valid_pct, 2)
                ),
            },
            "judge_calls": {
                **self.judge_calls.to_dict(),
                "schema_valid_pct": (
                    None if self.schema_valid_pct is None else round(self.schema_valid_pct, 2)
                ),
                "usable_pct": (
                    None if self.usable_call_pct is None else round(self.usable_call_pct, 2)
                ),
            },
            "run_to_run": {
                "overalls": [round(value, 4) for value in self.run_overalls],
                "mean": round(self.overall_mean, 4),
                "sd": None if self.overall_sd is None else round(self.overall_sd, 4),
                "range": round(self.overall_range, 4),
            },
            "gate": {
                "status": self.gate,
                "reason": self.gate_reason,
                "target_kappa": self.target_kappa,
                "min_pairs": self.min_pairs,
            },
            "metrics": [item.to_dict() for item in self.metrics],
        }


SOURCE_JUDGE = "judge"
SOURCE_CODE = "code"

Pair = tuple[int, int]
SourcedPair = tuple[int, int, str]
ScoredValue = tuple[int, str]


def _score_by_conversation(report: EvaluationReport) -> dict[str, dict[str, ScoredValue]]:
    """Scored raw findings (0-4) per conversation per metric, with what produced the score."""
    scored: dict[str, dict[str, ScoredValue]] = {}
    for conversation in report.conversations:
        scored[conversation.conversation_id] = {
            finding.metric_id: (
                finding.raw,
                SOURCE_JUDGE if finding.source.startswith("judge:") else SOURCE_CODE,
            )
            for finding in conversation.findings
        }
    return scored


def _split_pairs(items: Sequence[SourcedPair]) -> tuple[list[Pair], list[Pair]]:
    return (
        [(human, value) for human, value, _ in items],
        [(human, value) for human, value, source in items if source == SOURCE_JUDGE],
    )


def _metric_rows(
    *,
    labels: LabelledSet,
    report: EvaluationReport,
    scored: Mapping[str, Mapping[str, ScoredValue]],
    catalogue: Catalogue,
) -> tuple[tuple[MetricCalibration, ...], tuple[Pair, ...], tuple[Pair, ...]]:
    applicable = set(report.routing.applicable_ids)
    pair_by_metric: dict[str, list[SourcedPair]] = {}
    labelled_by_metric: dict[str, int] = {}
    out_by_metric: dict[str, int] = {}
    unassessable_by_metric: dict[str, int] = {}
    unmatched_by_metric: dict[str, int] = {}

    for conversation_id, ratings in labels.labels.items():
        conversation_scored = scored.get(conversation_id)
        for metric_id, human in ratings.items():
            labelled_by_metric[metric_id] = labelled_by_metric.get(metric_id, 0) + 1
            if conversation_scored is None:
                unmatched_by_metric[metric_id] = unmatched_by_metric.get(metric_id, 0) + 1
                continue
            if metric_id not in applicable:
                out_by_metric[metric_id] = out_by_metric.get(metric_id, 0) + 1
                continue
            scored_value = conversation_scored.get(metric_id)
            if scored_value is None:
                unassessable_by_metric[metric_id] = unassessable_by_metric.get(metric_id, 0) + 1
                continue
            value, source = scored_value
            pair_by_metric.setdefault(metric_id, []).append((human, value, source))

    rows: list[MetricCalibration] = []
    all_pairs: list[Pair] = []
    judge_pairs: list[Pair] = []
    for metric_id in sorted(labelled_by_metric):
        metric = catalogue.require(metric_id)
        items = pair_by_metric.get(metric_id, [])
        every, judged = _split_pairs(items)
        all_pairs.extend(every)
        judge_pairs.extend(judged)
        rows.append(
            MetricCalibration(
                metric_id=metric_id,
                name=metric.name,
                dimension=metric.dimension.value,
                labelled=labelled_by_metric[metric_id],
                assessed=len(every),
                judge_assessed=len(judged),
                code_assessed=len(every) - len(judged),
                out_of_scope=out_by_metric.get(metric_id, 0),
                unassessable=unassessable_by_metric.get(metric_id, 0),
                unmatched=unmatched_by_metric.get(metric_id, 0),
                agreement=agreement(every),
                judge_agreement=agreement(judged),
            )
        )
    return tuple(rows), tuple(all_pairs), tuple(judge_pairs)


def _gate(
    *,
    labels: LabelledSet,
    judge_agreement: Agreement,
    target_kappa: float | None,
    min_pairs: int,
) -> tuple[str, str]:
    if target_kappa is None:
        return GATE_NOT_REQUESTED, "no target kappa set: the report is informational"
    if not labels.human:
        return (
            GATE_REFUSED,
            f"labels are {labels.provenance!r}; a release can only be gated on human labels",
        )
    if judge_agreement.n < min_pairs:
        return (
            GATE_INSUFFICIENT,
            f"{judge_agreement.n} judge-scored pairs is below the {min_pairs} needed to decide",
        )
    if judge_agreement.kappa is None:
        return GATE_INSUFFICIENT, judge_agreement.note
    if judge_agreement.kappa >= target_kappa:
        return (
            GATE_PASSED,
            f"judge kappa {judge_agreement.kappa:.6f} ≥ target {target_kappa:.6f}",
        )
    return (
        GATE_FAILED,
        f"judge kappa {judge_agreement.kappa:.6f} < target {target_kappa:.6f}",
    )


def calibrate(
    conversations: Sequence[Conversation],
    *,
    labels: LabelledSet,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
    rubrics: RubricSet,
    judge_name: str = "fake",
    provider: ModelProvider | None = None,
    panel: Mapping[str, Judge] | None = None,
    mode: Mode = Mode.PASSIVE,
    runs: int = DEFAULT_RUNS,
    target_kappa: float | None = None,
    min_pairs: int = DEFAULT_MIN_PAIRS,
) -> CalibrationReport:
    """Run evaluation `runs` times and compare the first run's scores with the labels.

    Repeating the run measures judge noise; it is not an average. Every run is a complete evaluation,
    so `runs` multiplies model calls. Agreement, evidence and call figures come from the first run;
    the run-to-run block covers all of them.

    Raises:
        ValueError: for invalid `runs`, `target_kappa` or `min_pairs`.
        ConfigurationError: for a profile mismatch or a stale conversation hash.
    """
    if runs < 1:
        raise ValueError("runs must be at least 1")
    if target_kappa is not None and not 0.0 <= target_kappa <= 1.0:
        raise ValueError(f"target_kappa must be between 0 and 1, got {target_kappa}")
    if min_pairs < 1:
        raise ValueError("min_pairs must be at least 1")
    if labels.profile is not None and labels.profile != profile.id:
        raise ConfigurationError(
            f"the labelled set was collected for profile {labels.profile!r}, not {profile.id!r}"
        )

    # Hash verification happens before the first model call: a stale set is a free error to find and
    # an expensive one to discover after `runs` complete evaluations.
    content_hashes = {
        conversation.conversation_id: conversation_hash(conversation)
        for conversation in conversations
        if conversation.conversation_id in labels.labels
    }
    stale = sorted(
        conversation_id
        for conversation_id, expected in labels.hashes.items()
        if conversation_id in content_hashes
        and content_hashes[conversation_id] != expected
    )
    if stale:
        raise ConfigurationError(
            "the labelled set was recorded against different conversation text: "
            + ", ".join(stale[:10])
        )

    reports = [
        evaluate(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            judge_name=judge_name,
            provider=provider,
            panel=panel,
            mode=mode,
        )
        for _ in range(runs)
    ]
    first = reports[0]
    scored = _score_by_conversation(first)
    rows, pairs, judge_pairs = _metric_rows(
        labels=labels, report=first, scored=scored, catalogue=catalogue
    )

    run_ids = {conversation.conversation_id for conversation in first.conversations}
    unmatched_labels = tuple(sorted(set(labels.labels) - run_ids))
    unlabelled = tuple(sorted(run_ids - set(labels.labels)))

    judged = [
        finding
        for conversation in first.conversations
        for finding in (*conversation.findings, *conversation.rejected)
        if finding.source.startswith("judge:") and finding.raw is not None
    ]
    overalls = tuple(report.scores.overall for report in reports)
    overall_mean = sum(overalls) / len(overalls)
    overall_sd = statistics.stdev(overalls) if len(overalls) >= 2 else None
    overall_range = max(overalls) - min(overalls)
    pooled = agreement(pairs)
    judge_pooled = agreement(judge_pairs)
    gate, gate_reason = _gate(
        labels=labels,
        judge_agreement=judge_pooled,
        target_kappa=target_kappa,
        min_pairs=min_pairs,
    )

    return CalibrationReport(
        set_name=labels.name,
        set_version=labels.version,
        provenance=labels.provenance,
        notes=labels.notes,
        profile_id=profile.id,
        profile_version=profile.version,
        rubric_hash=rubrics.version_hash,
        judge_name=judge_name,
        runs=runs,
        conversations_in_run=len(first.conversations),
        conversations_labelled=len(labels.labels),
        conversations_matched=len(labels.labels) - len(unmatched_labels),
        content_hashes=content_hashes,
        ratings_total=labels.rating_count,
        pairs_assessed=len(pairs),
        pairs_judge=len(judge_pairs),
        pairs_code=len(pairs) - len(judge_pairs),
        pairs_out_of_scope=sum(row.out_of_scope for row in rows),
        pairs_unassessable=sum(row.unassessable for row in rows),
        unmatched_ratings=sum(row.unmatched for row in rows),
        agreement=pooled,
        judge_agreement=judge_pooled,
        metrics=rows,
        judged_findings=len(judged),
        evidence_valid=sum(1 for finding in judged if finding.evidence_verified),
        judge_calls=first.judge_calls,
        run_overalls=overalls,
        overall_mean=overall_mean,
        overall_sd=overall_sd,
        overall_range=overall_range,
        target_kappa=target_kappa,
        min_pairs=min_pairs,
        gate=gate,
        gate_reason=gate_reason,
        unmatched_labels=unmatched_labels,
        unlabelled_conversations=unlabelled,
    )


__all__ = [
    "DEFAULT_MIN_PAIRS",
    "DEFAULT_RUNS",
    "GATE_FAILED",
    "GATE_INSUFFICIENT",
    "GATE_NOT_REQUESTED",
    "GATE_PASSED",
    "GATE_REFUSED",
    "CalibrationReport",
    "MetricCalibration",
    "calibrate",
]
