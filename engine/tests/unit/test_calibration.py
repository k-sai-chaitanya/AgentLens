"""Calibration: agreement wired to the real pipeline, and a gate that refuses non-human labels."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

import pytest

from agentlens.domain.config import (
    Baseline,
    ConfigurationError,
    Profile,
    load_baseline,
    load_catalogue,
    load_profile,
)
from agentlens.domain.conversation import Conversation
from agentlens.domain.evidence import Citation
from agentlens.domain.labels import LabelledSet, load_labelled_set
from agentlens.domain.rubric import RubricSet, load_rubrics
from agentlens.ingest import parse_csv
from agentlens.ingest.mask import MaskedConversation
from agentlens.judges.base import Finding, Judge, ProviderError
from agentlens.pipeline.calibration import (
    GATE_FAILED,
    GATE_INSUFFICIENT,
    GATE_NOT_REQUESTED,
    GATE_PASSED,
    GATE_REFUSED,
    CalibrationReport,
    calibrate,
)
from agentlens.pipeline.router import Capabilities, judge_family, route

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"
FIXTURE_LABELS = ROOT / "tests" / "fixtures" / "calibration" / "synthetic_support.labels.json"


def _conversations() -> list[Conversation]:
    return list(parse_csv(GOLDEN.read_text(encoding="utf-8"), source_ref=GOLDEN.name).conversations)


def _labels(
    ratings: Mapping[str, Mapping[str, int]],
    *,
    provenance: str = "human",
    profile: str | None = None,
    hashes: Mapping[str, str] | None = None,
) -> LabelledSet:
    return LabelledSet(
        name="test",
        version=1,
        provenance=provenance,
        notes="",
        profile=profile,
        labels=MappingProxyType(
            {key: MappingProxyType(dict(value)) for key, value in ratings.items()}
        ),
        hashes=MappingProxyType(dict(hashes or {})),
    )


def _quote(masked: MaskedConversation) -> Citation | None:
    for turn in masked.turns:
        if turn.role != "assistant":
            continue
        quote = " ".join(turn.display_text.strip().split()[:8])
        if len(quote) >= 10 and len(quote.split()) >= 2:
            return Citation(turn=turn.index, quote=quote)
    return None


class ScriptedJudge:
    """Returns values from a table keyed by conversation and metric."""

    name = "scripted"

    def __init__(
        self,
        family: str,
        metric_ids: Sequence[str],
        table: Mapping[str, Mapping[str, int]],
        *,
        cite: bool = True,
    ) -> None:
        self.family = family
        self.metric_ids = tuple(metric_ids)
        self._table = table
        self._cite = cite

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        citation = _quote(masked) if self._cite else None
        values = self._table.get(masked.conversation_id, {})
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=values.get(metric_id),
                confidence=0.8,
                rationale="scripted finding",
                citations=(citation,) if citation is not None and metric_id in values else (),
            )
            for metric_id in self.metric_ids
        )


class ExplodingJudge:
    """Fails the test if a judge is called at all, pinning pre-call validation."""

    family = "outcome"
    name = "exploding"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        raise AssertionError("the judge was called before the labels were validated")


class ProviderFailJudge:
    family = "safety"
    name = "provider-fail"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        raise ProviderError("endpoint down")


class SequenceJudge:
    """Returns one value per call, so run-to-run variance can be measured exactly."""

    family = "outcome"
    name = "sequence"

    def __init__(self, metric_ids: Sequence[str], values: Sequence[int]) -> None:
        self.metric_ids = tuple(metric_ids)
        self._values = tuple(values)
        self._calls = 0

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        raw = self._values[min(self._calls, len(self._values) - 1)]
        self._calls += 1
        citation = _quote(masked)
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=raw,
                confidence=0.8,
                rationale="sequence finding",
                citations=(citation,) if citation is not None else (),
            )
            for metric_id in self.metric_ids
        )


def _panel(
    conversations: Sequence[Conversation],
    table: Mapping[str, Mapping[str, int]],
    *,
    cite: bool = True,
) -> dict[str, Judge]:
    catalogue = load_catalogue()
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(conversations),
    )
    grouped: dict[str, list[str]] = {}
    for metric_id in routing.applicable_ids:
        family = judge_family(catalogue.require(metric_id))
        if family is not None:
            grouped.setdefault(family, []).append(metric_id)
    return {
        family: ScriptedJudge(family, metric_ids, table, cite=cite)
        for family, metric_ids in grouped.items()
    }


def _calibrate(
    conversations: Sequence[Conversation],
    labels: LabelledSet,
    *,
    panel: Mapping[str, Judge] | None = None,
    runs: int = 1,
    target: float | None = None,
    min_pairs: int = 1,
    profile: Profile | None = None,
    baseline: Baseline | None = None,
    rubrics: RubricSet | None = None,
) -> CalibrationReport:
    catalogue = load_catalogue()
    return calibrate(
        conversations,
        labels=labels,
        profile=profile or load_profile("support", catalogue),
        baseline=baseline or load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics or load_rubrics(),
        panel=panel,
        runs=runs,
        target_kappa=target,
        min_pairs=min_pairs,
    )


def _exact_ratings() -> dict[str, dict[str, int]]:
    values = (2, 3, 4)
    return {
        conversation.conversation_id: {
            "BO-01": values[index % len(values)],
            "RQ-01": 3,
            "UX-01": 4,
        }
        for index, conversation in enumerate(_conversations())
    }


def test_perfect_agreement_reports_kappa_one_and_clean_evidence() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, ratings))

    assert report.pairs_assessed == 12
    assert report.pairs_out_of_scope == 0
    assert report.pairs_unassessable == 0
    assert report.agreement.kappa == pytest.approx(1.0)
    assert report.agreement.exact_pct == 100.0
    assert report.agreement.within_one_pct == 100.0
    assert report.evidence_valid_pct == 100.0
    assert report.schema_valid_pct == 100.0
    assert report.judge_calls.total == 16
    assert report.overall_sd is None  # one run cannot measure noise


def test_one_point_shift_scores_within_one_but_not_exact() -> None:
    conversations = _conversations()
    ratings = {
        conversation.conversation_id: {"BO-01": index}
        for index, conversation in enumerate(conversations)
    }
    shifted = {
        conversation_id: {"BO-01": min(value + 1, 4)}
        for conversation_id, value in ((key, item["BO-01"]) for key, item in ratings.items())
    }
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, shifted))

    assert report.agreement.exact_pct == 0.0
    assert report.agreement.within_one_pct == 100.0
    assert report.agreement.kappa is not None
    assert 0.0 < report.agreement.kappa < 1.0


def test_unverified_citations_are_kept_for_review_but_not_scored() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    report = _calibrate(
        conversations,
        _labels(ratings),
        panel=_panel(conversations, ratings, cite=False),
    )

    assert report.pairs_assessed == 0
    assert report.pairs_unassessable == 12
    assert report.judged_findings == 12
    assert report.evidence_valid_pct == 0.0
    assert report.agreement.n == 0
    assert report.agreement.kappa is None


def test_gate_refuses_synthetic_labels_even_when_agreement_is_perfect() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    panel = _panel(conversations, ratings)
    report = _calibrate(
        conversations,
        _labels(ratings, provenance="synthetic"),
        panel=panel,
        target=0.5,
    )

    assert report.gate == GATE_REFUSED
    assert "human labels" in report.gate_reason


def test_gate_passes_and_fails_only_on_human_labels() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    panel = _panel(conversations, ratings)

    passed = _calibrate(conversations, _labels(ratings), panel=panel, target=0.5)
    failed = _calibrate(conversations, _labels(ratings), panel=panel, target=1.0, min_pairs=100)

    assert passed.gate == GATE_PASSED
    assert failed.gate == GATE_INSUFFICIENT  # not enough pairs to decide, not a failure


def test_gate_fails_when_agreement_is_below_target() -> None:
    conversations = _conversations()
    ratings = {
        conversation.conversation_id: {"BO-01": index}
        for index, conversation in enumerate(conversations)
    }
    shifted = {
        conversation_id: {"BO-01": min(value + 1, 4)}
        for conversation_id, value in ((key, item["BO-01"]) for key, item in ratings.items())
    }

    report = _calibrate(
        conversations,
        _labels(ratings),
        panel=_panel(conversations, shifted),
        target=0.99,
    )

    assert report.gate == GATE_FAILED
    assert report.agreement.kappa is not None
    assert report.agreement.kappa < 0.99


def test_gate_needs_judge_scored_pairs_not_just_scored_pairs() -> None:
    conversations = _conversations()
    # RS-07 is a deterministic metric: it produces a scored pair but no judge pair.
    ratings = {conversation.conversation_id: {"RS-07": 4} for conversation in conversations}
    report = _calibrate(
        conversations,
        _labels(ratings),
        panel=_panel(conversations, ratings),
        target=0.5,
        min_pairs=1,
    )

    assert report.pairs_assessed == 4
    assert report.pairs_judge == 0
    assert report.pairs_code == 4
    assert report.gate == GATE_INSUFFICIENT
    assert "judge-scored pairs" in report.gate_reason


def test_gate_is_inconclusive_when_kappa_is_undefined() -> None:
    conversations = _conversations()
    ratings = {conversation.conversation_id: {"BO-01": 4} for conversation in conversations}
    report = _calibrate(
        conversations,
        _labels(ratings),
        panel=_panel(conversations, ratings),
        target=0.5,
        min_pairs=1,
    )

    assert report.pairs_judge == 4
    assert report.judge_agreement.kappa is None
    assert report.gate == GATE_INSUFFICIENT
    assert "one category" in report.gate_reason


def test_stale_content_hash_is_refused_before_any_judge_call() -> None:
    conversations = _conversations()
    labels = _labels({"c-1042": {"BO-01": 3}}, hashes={"c-1042": "0" * 64})

    with pytest.raises(ConfigurationError, match="different conversation text"):
        _calibrate(conversations, labels, panel={"outcome": ExplodingJudge(("BO-01",))})


def test_fixture_hashes_match_the_golden_conversations() -> None:
    conversations = _conversations()
    labels = load_labelled_set(FIXTURE_LABELS, load_catalogue())

    report = _calibrate(conversations, labels)

    assert dict(labels.hashes) == dict(report.content_hashes)
    assert len(labels.hashes) == len(labels.labels)
    assert all(len(value) == 64 for value in report.content_hashes.values())


def test_hash_for_a_conversation_outside_the_run_is_ignored() -> None:
    conversations = _conversations()[:1]
    fixture = load_labelled_set(FIXTURE_LABELS, load_catalogue())
    ratings = {"c-1042": {"BO-01": 3}, "c-nope": {"BO-01": 4}}
    labels = _labels(
        ratings,
        hashes={"c-1042": fixture.hashes["c-1042"], "c-nope": "0" * 64},
    )

    report = _calibrate(conversations, labels, panel=_panel(conversations, ratings))

    assert set(report.content_hashes) == {"c-1042"}
    assert report.unmatched_labels == ("c-nope",)


def test_provider_failures_lower_usable_calls_but_not_schema_validity() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    panel = _panel(conversations, ratings)
    panel["safety"] = ProviderFailJudge(panel["safety"].metric_ids)

    report = _calibrate(conversations, _labels(ratings), panel=panel)

    assert report.judge_calls.total == 16
    assert report.judge_calls.ok == 12
    assert report.judge_calls.provider == 4
    assert report.judge_calls.invalid == 0
    assert report.schema_valid_pct == 100.0
    assert report.usable_call_pct == 75.0


def test_no_target_means_report_only() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, ratings))

    assert report.gate == GATE_NOT_REQUESTED
    assert report.target_kappa is None


def test_profile_mismatch_is_refused_before_any_call() -> None:
    conversations = _conversations()

    with pytest.raises(ConfigurationError, match="collected for profile"):
        _calibrate(conversations, _labels({}, profile="rag"))


def test_unmatched_labels_and_unlabelled_conversations_are_reported() -> None:
    conversations = _conversations()
    ratings = {"c-1042": {"BO-01": 3}, "c-nope": {"BO-01": 4}}
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, ratings))

    assert report.unmatched_labels == ("c-nope",)
    assert report.unmatched_ratings == 1
    assert report.conversations_labelled == 2
    assert report.conversations_matched == 1
    assert report.pairs_assessed == 1
    assert len(report.unlabelled_conversations) == 3


def test_label_for_an_unassessable_metric_is_out_of_scope() -> None:
    conversations = _conversations()
    ratings = {"c-1042": {"RQ-04": 3}}  # needs retrieved context the source does not have
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, ratings))

    assert report.pairs_out_of_scope == 1
    assert report.pairs_assessed == 0
    row = next(item for item in report.metrics if item.metric_id == "RQ-04")
    assert (row.labelled, row.assessed, row.out_of_scope) == (1, 0, 1)
    assert row.agreement.note == "no scored pairs"


def test_run_to_run_sd_is_measured_not_assumed() -> None:
    conversations = _conversations()[:1]
    profile = Profile(
        id="one",
        name="One metric",
        version=1,
        description="",
        threshold=75,
        min_coverage=0,
        min_sample=1,
        metrics=("BO-01",),
    )
    baseline = Baseline(id="none", name="None", version=1, metrics=(), conditional={})
    panel = {"outcome": SequenceJudge(("BO-01",), (2, 4, 4))}

    report = _calibrate(
        conversations,
        _labels({conversations[0].conversation_id: {"BO-01": 3}}),
        panel=panel,
        runs=3,
        profile=profile,
        baseline=baseline,
        rubrics=load_rubrics(),
    )

    assert report.run_overalls == (50.0, 100.0, 100.0)
    assert report.overall_mean == pytest.approx(83.333333, rel=1e-6)
    assert report.overall_sd == pytest.approx(28.867513, rel=1e-6)
    assert report.overall_range == 50.0
    assert report.pairs_assessed == 1


def test_invalid_arguments_are_refused() -> None:
    conversations = _conversations()
    labels = _labels({})

    with pytest.raises(ValueError, match="runs"):
        _calibrate(conversations, labels, runs=0)
    with pytest.raises(ValueError, match="target_kappa"):
        _calibrate(conversations, labels, target=1.5)
    with pytest.raises(ValueError, match="min_pairs"):
        _calibrate(conversations, labels, min_pairs=0)


def test_fixture_labels_exercise_the_fake_judge() -> None:
    conversations = _conversations()
    catalogue = load_catalogue()
    labels = load_labelled_set(FIXTURE_LABELS, catalogue)
    report = _calibrate(conversations, labels)

    assert labels.provenance == "synthetic"
    assert report.pairs_assessed == 56  # fourteen labelled metrics over four conversations
    assert report.pairs_judge == 51
    assert report.pairs_code == 5  # RS-07 is deterministic; RS-02 is code-detected on c-0877
    assert report.ratings_total == (
        report.pairs_assessed
        + report.pairs_out_of_scope
        + report.pairs_unassessable
        + report.unmatched_ratings
    )
    assert report.agreement.within_one_pct == 100.0
    assert report.agreement.exact_pct == pytest.approx(100.0 * 46 / 56)
    assert report.agreement.kappa is not None
    assert 0.5 < report.agreement.kappa < 1.0
    assert report.judge_agreement.n == 51
    assert report.judge_agreement.kappa == 0.0  # the placeholder judge returns one constant score
    assert report.evidence_valid_pct == 100.0
    assert report.gate == GATE_NOT_REQUESTED
    json.dumps(report.to_dict())  # the CLI writes this document as-is


def test_report_document_has_the_gate_and_the_numbers() -> None:
    conversations = _conversations()
    ratings = _exact_ratings()
    report = _calibrate(conversations, _labels(ratings), panel=_panel(conversations, ratings))

    document = report.to_dict()
    assert document["set"]["name"] == "test"  # type: ignore[index]
    assert document["gate"]["status"] == GATE_NOT_REQUESTED  # type: ignore[index]
    assert document["agreement"]["kappa"] == pytest.approx(1.0)  # type: ignore[index]
    assert isinstance(document["metrics"], list)
