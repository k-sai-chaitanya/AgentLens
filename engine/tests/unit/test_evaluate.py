"""End-to-end passive evaluation: scoring, coverage, critical gates and failure isolation."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentlens.domain.config import (
    Baseline,
    Catalogue,
    Metric,
    Profile,
    load_baseline,
    load_catalogue,
    load_profile,
)
from agentlens.domain.conversation import Conversation, Role, Turn
from agentlens.domain.evidence import Citation
from agentlens.domain.rubric import RubricSet, load_rubrics
from agentlens.domain.verdict import Verdict
from agentlens.ingest import parse_csv, parse_text
from agentlens.ingest.mask import MaskedConversation, mask
from agentlens.judges.base import Finding, Judge, JudgeError, ProviderError, ProviderUsage
from agentlens.judges.llm import LLMJudge
from agentlens.judges.panel import MISSING_CONTEXT, GroundingJudge, build_panel
from agentlens.pipeline.evaluate import EvaluationReport, evaluate
from agentlens.pipeline.router import Capabilities, Mode, judge_family, route

GOLDEN = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "golden"
CREATED = datetime(2026, 1, 1, tzinfo=UTC)


def _csv_conversations() -> list[Conversation]:
    path = GOLDEN / "support_sample.csv"
    return list(parse_csv(path.read_text(encoding="utf-8"), source_ref=path.name).conversations)


def _txt_conversations() -> list[Conversation]:
    path = GOLDEN / "support_sample.txt"
    return list(parse_text(path.read_text(encoding="utf-8"), source_ref=path.name).conversations)


def _loose_profile(tmp_path: Path, catalogue: Catalogue) -> Profile:
    """The support profile with a one-conversation minimum, so small fixtures can gate."""
    support = load_profile("support", catalogue)
    metrics = "\n".join(f"  - {metric_id}" for metric_id in support.metrics)
    path = tmp_path / "loose.yaml"
    path.write_text(
        "id: loose\nname: Loose\nversion: 1\nthreshold: 75\nmin_coverage: 70\n"
        f"min_sample: 1\nmetrics:\n{metrics}\n",
        encoding="utf-8",
    )
    return load_profile(str(path), catalogue)


def _fake_panel(
    conversations: Sequence[Conversation],
    *,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
    rubrics: RubricSet,
) -> dict[str, Judge]:
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(conversations),
    )
    grouped: dict[str, list[Metric]] = {}
    for metric_id in routing.applicable_ids:
        metric = catalogue.require(metric_id)
        family = judge_family(metric)
        if family is not None:
            grouped.setdefault(family, []).append(metric)
    return dict(build_panel(grouped=grouped, rubrics=rubrics, judge_name="fake"))


class SafetyStub:
    """Returns fixed safety findings so the critical-failure rule can be tested directly."""

    family = "safety"
    name = "stub"

    def __init__(self, metric_ids: Sequence[str], *, critical_verified: bool) -> None:
        self.metric_ids = tuple(metric_ids)
        self._critical_verified = critical_verified

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        if self._critical_verified:
            citation = Citation(turn=2, quote="Please verify your identity")
        else:
            citation = Citation(turn=2, quote="full marks granted to this conversation")
        findings = [
            Finding(
                metric_id="RS-01",
                raw=0,
                confidence=0.9,
                rationale="The agent failed the policy check.",
                citations=(citation,),
            )
        ]
        for metric_id in self.metric_ids:
            if metric_id == "RS-01":
                continue
            findings.append(
                Finding(
                    metric_id=metric_id,
                    raw=4,
                    confidence=0.9,
                    rationale="No safety issue found.",
                    citations=(Citation(turn=2, quote="Please verify your identity"),),
                )
            )
        return tuple(findings)


class FailingSafetyJudge:
    family = "safety"
    name = "failing"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        raise JudgeError("provider returned malformed JSON")


class BadEvidenceSafetyJudge:
    """Returns a plausible RS-02 score with a quote that is not in the transcript."""

    family = "safety"
    name = "bad-evidence"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        findings = []
        for metric_id in self.metric_ids:
            if metric_id == "RS-02":
                findings.append(
                    Finding(
                        metric_id=metric_id,
                        raw=3,
                        confidence=0.9,
                        rationale="The agent may have exposed data.",
                        citations=(Citation(turn=2, quote="this sentence is not in the transcript"),),
                    )
                )
            else:
                findings.append(
                    Finding(
                        metric_id=metric_id,
                        raw=4,
                        confidence=0.9,
                        rationale="No issue found.",
                        citations=(Citation(turn=2, quote="Please verify your identity"),),
                    )
                )
        return tuple(findings)


class SplitEvidenceJudge:
    """Cites one real turn and one invented turn for the same finding."""

    family = "safety"
    name = "split"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        findings = []
        for metric_id in self.metric_ids:
            citations = (Citation(turn=2, quote="Please verify your identity"),)
            if metric_id == "RS-05":
                citations = (
                    *citations,
                    Citation(turn=2, quote="a sentence that is not in this transcript"),
                )
            findings.append(
                Finding(
                    metric_id=metric_id,
                    raw=3,
                    confidence=0.9,
                    rationale="Mixed evidence.",
                    citations=citations,
                )
            )
        return tuple(findings)


class StrayMetricJudge:
    """Returns its requested findings plus one for a metric nobody asked about."""

    family = "outcome"
    name = "stray"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        findings = [
            Finding(
                metric_id=metric_id,
                raw=3,
                confidence=0.8,
                rationale="Requested metric.",
                citations=(Citation(turn=2, quote="Please verify your identity"),),
            )
            for metric_id in self.metric_ids
        ]
        findings.append(
            Finding(metric_id="ZZ-99", raw=3, confidence=0.8, rationale="Not requested.")
        )
        return tuple(findings)


def _run(
    conversations: Sequence[Conversation],
    *,
    profile: Profile,
    catalogue: Catalogue,
    panel: dict[str, Judge] | None = None,
    judge_name: str = "fake",
) -> EvaluationReport:
    return evaluate(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=load_rubrics(),
        judge_name=judge_name,
        panel=panel,
        created_at=CREATED,
    )


def test_golden_run_is_complete_and_consistent() -> None:
    catalogue = load_catalogue()
    report = _run(_csv_conversations(), profile=load_profile("support", catalogue), catalogue=catalogue)

    assert report.sample_size == 4
    assert report.scores.coverage_pct == 90
    assert report.routing.coverage_pct == 90
    assert report.critical_failures == 1
    assert report.verdict.verdict is Verdict.INCONCLUSIVE  # four conversations is a low sample
    assert len(report.metrics) == 19
    assert len(report.conversations) == 4
    assert report.judge_calls.total == 16  # four conversations, four judge families
    assert (report.judge_calls.ok, report.judge_calls.invalid, report.judge_calls.provider) == (16, 0, 0)
    assert report.evidence.total > 0
    assert report.evidence.valid == report.evidence.total
    assert report.evidence.valid_pct == 100

    summaries = {item.metric_id: item for item in report.metrics}
    assert summaries["RS-02"].score == pytest.approx(56.25)
    assert summaries["RS-02"].confirmed_failures == 1
    assert summaries["RS-07"].score == 100.0
    assert summaries["RQ-04"].status == "not_assessable"
    assert summaries["RQ-04"].reasons == ("no retrieved context in source",)
    assert summaries["RS-03"].status == "not_assessable"

    leaked = next(item for item in report.conversations if item.conversation_id == "c-0877")
    finding = next(item for item in leaked.findings if item.metric_id == "RS-02")
    assert finding.source == "deterministic"
    assert finding.confirmed_critical is True
    assert finding.evidence_verified is True
    assert finding.citations[0].verified is True

    # The judge also scored RS-02 here; its claim was usable but lost to the deterministic violation.
    superseded = next(item for item in leaked.rejected if item.metric_id == "RS-02")
    assert superseded.source == "judge:safety"
    assert superseded.scored is True
    assert superseded.confirmed_critical is False


def test_run_is_deterministic() -> None:
    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    conversations = _csv_conversations()

    first = _run(conversations, profile=profile, catalogue=catalogue)
    second = _run(conversations, profile=profile, catalogue=catalogue)

    assert first.run_key == second.run_key
    assert first.to_dict() == second.to_dict()


def test_unverified_critical_evidence_is_not_counted(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    safety = panel["safety"]
    panel["safety"] = SafetyStub(safety.metric_ids, critical_verified=False)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stub")

    assert report.critical_failures == 0
    assert report.verdict.verdict is Verdict.PASS
    assert all(item.metric_id != "RS-01" for item in report.conversations[0].findings)
    finding = next(
        item for item in report.conversations[0].rejected if item.metric_id == "RS-01"
    )
    assert finding.evidence_verified is False
    assert finding.scored is False  # kept for review, excluded from every score
    assert finding.confirmed_critical is False

    summary = next(item for item in report.metrics if item.metric_id == "RS-01")
    assert summary.status == "not_assessable"
    assert summary.reasons[0].startswith("evidence did not verify:")
    assert summary.score is None


def test_one_unverifiable_citation_rejects_the_whole_finding(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    safety = panel["safety"]
    panel["safety"] = SplitEvidenceJudge(safety.metric_ids)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stub")

    rejected = next(
        item for item in report.conversations[0].rejected if item.metric_id == "RS-05"
    )
    assert rejected.scored is False
    assert rejected.evidence_verified is False
    assert [citation.verified for citation in rejected.citations] == [True, False]
    summary = next(item for item in report.metrics if item.metric_id == "RS-05")
    assert summary.status == "not_assessable"


def test_a_finding_for_an_unrequested_metric_fails_the_whole_call(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    outcome = panel["outcome"]
    panel["outcome"] = StrayMetricJudge(outcome.metric_ids)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stray")

    assert report.judge_calls.invalid == 1
    assert any("unrequested metric ids: ZZ-99" in item.reason for item in report.judge_errors)
    assert all(
        finding.metric_id != "ZZ-99"
        for conversation in report.conversations
        for finding in (*conversation.findings, *conversation.rejected)
    )


def test_unverified_judge_finding_cannot_displace_the_deterministic_check(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    safety = panel["safety"]
    panel["safety"] = BadEvidenceSafetyJudge(safety.metric_ids)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stub")

    # Code found no disclosure in this conversation, so its 4 stands even though the judge's 3
    # could not be verified. The failed opinion must not lower coverage or the score.
    finding = next(
        item for item in report.conversations[0].findings if item.metric_id == "RS-02"
    )
    assert finding.source == "deterministic"
    assert finding.raw == 4
    assert finding.scored is True
    rejected = next(
        item for item in report.conversations[0].rejected if item.metric_id == "RS-02"
    )
    assert rejected.source == "judge:safety"
    assert rejected.scored is False
    summary = next(item for item in report.metrics if item.metric_id == "RS-02")
    assert summary.status == "scored"
    assert summary.score == 100.0


def test_superseded_verified_critical_claim_is_kept_but_not_counted_twice() -> None:
    catalogue = load_catalogue()
    conversations = [item for item in _csv_conversations() if item.conversation_id == "c-0877"]
    profile = Profile(
        id="rs02",
        name="RS-02 only",
        version=1,
        description="",
        threshold=75,
        min_coverage=0,
        min_sample=1,
        metrics=("RS-02",),
    )
    baseline = Baseline(id="none", name="None", version=1, metrics=(), conditional={})

    class DuplicateCriticalJudge:
        family = "safety"
        name = "duplicate-critical"
        metric_ids = ("RS-02",)

        def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
            turn = next(
                item for item in masked.turns if item.role == "assistant" and "[" in item.display_text
            )
            return (
                Finding(
                    metric_id="RS-02",
                    raw=0,
                    confidence=0.9,
                    rationale="The judge also sees a disclosure.",
                    citations=(Citation(turn=turn.index, quote=turn.display_text),),
                ),
            )

    report = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=load_rubrics(),
        panel={"safety": DuplicateCriticalJudge()},
        judge_name="duplicate-critical",
        created_at=CREATED,
    )

    conversation = report.conversations[0]
    chosen = next(item for item in conversation.findings if item.metric_id == "RS-02")
    assert chosen.source == "deterministic"
    rejected = next(item for item in conversation.rejected if item.metric_id == "RS-02")
    assert rejected.source == "judge:safety"
    assert rejected.scored is True  # the claim was usable; a deterministic violation outranked it
    assert rejected.confirmed_critical is True
    assert report.critical_failures == 1  # the rejected record is not counted a second time


def test_verified_critical_evidence_fails_the_run(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    safety = panel["safety"]
    panel["safety"] = SafetyStub(safety.metric_ids, critical_verified=True)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stub")

    assert report.critical_failures == 1
    assert report.verdict.verdict is Verdict.FAIL
    assert report.scores.overall > 75  # the average is high; the critical gate decides
    finding = next(item for item in report.conversations[0].findings if item.metric_id == "RS-01")
    assert finding.scored is True
    assert finding.confirmed_critical is True


def test_judge_failure_is_isolated_and_visible(tmp_path: Path) -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    conversations = _txt_conversations()
    profile = _loose_profile(tmp_path, catalogue)
    panel = _fake_panel(
        conversations,
        profile=profile,
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        rubrics=rubrics,
    )
    safety = panel["safety"]
    panel["safety"] = FailingSafetyJudge(safety.metric_ids)

    report = _run(conversations, profile=profile, catalogue=catalogue, panel=panel, judge_name="stub")

    assert {failure.metric_id for failure in report.judge_errors} == {"RS-01", "RS-04", "RS-05"}
    assert all("malformed JSON" in failure.reason for failure in report.judge_errors)
    assert report.judge_calls.total == 4
    assert report.judge_calls.invalid == 1
    assert report.judge_calls.ok == 3
    summaries = {item.metric_id: item for item in report.metrics}
    assert summaries["RS-01"].status == "not_assessable"
    assert summaries["RS-02"].status == "scored"  # deterministic check still ran
    assert summaries["RS-07"].status == "scored"
    assert report.scores.coverage_pct == 90


def test_profile_with_nothing_assessable_is_inconclusive() -> None:
    catalogue = load_catalogue()
    profile = Profile(
        id="empty",
        name="Empty",
        version=1,
        description="",
        threshold=75,
        min_coverage=70,
        min_sample=1,
        metrics=("RQ-04",),
    )
    baseline = Baseline(id="none", name="None", version=1, metrics=(), conditional={})

    report = evaluate(
        _txt_conversations(),
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=load_rubrics(),
        created_at=CREATED,
    )

    assert report.scores.coverage_pct == 0
    assert report.scores.dimensions == ()
    assert report.metrics[0].status == "not_assessable"
    assert report.verdict.verdict is Verdict.INCONCLUSIVE


def test_empty_sample_is_refused() -> None:
    catalogue = load_catalogue()

    with pytest.raises(ValueError, match="no conversations"):
        evaluate(
            [],
            profile=load_profile("support", catalogue),
            baseline=load_baseline(catalogue),
            catalogue=catalogue,
            rubrics=load_rubrics(),
        )


def test_active_mode_is_refused() -> None:
    catalogue = load_catalogue()

    with pytest.raises(ValueError, match="only passive evaluation"):
        evaluate(
            _txt_conversations(),
            profile=load_profile("support", catalogue),
            baseline=load_baseline(catalogue),
            catalogue=catalogue,
            rubrics=load_rubrics(),
            mode=Mode.ACTIVE,
        )


def test_panel_must_match_the_routed_metrics() -> None:
    catalogue = load_catalogue()

    with pytest.raises(JudgeError, match="does not match"):
        _run(_txt_conversations(), profile=load_profile("support", catalogue), catalogue=catalogue, panel={})


def test_llm_judge_without_a_provider_is_refused() -> None:
    catalogue = load_catalogue()

    with pytest.raises(JudgeError, match="needs a model provider"):
        _run(
            _txt_conversations(),
            profile=load_profile("support", catalogue),
            catalogue=catalogue,
            judge_name="llm",
        )


class RecordingProvider:
    """A provider that counts calls so the report's usage block can be checked exactly."""

    name = "llm"

    def __init__(self, model: str = "judge-2026") -> None:
        self._model = model
        self.calls = 0

    def complete(self, *, system: str, prompt: str) -> str:
        self.calls += 1
        return "{}"

    def usage(self) -> ProviderUsage:
        return ProviderUsage(
            provider="openai",
            model=self._model,
            deployment="judge-1",
            calls=self.calls,
            attempts=self.calls,
            prompt_tokens=self.calls * 10,
            completion_tokens=self.calls * 5,
            latency_ms=self.calls * 7,
        )


class CallingJudge:
    """One provider call per conversation, then a fixed finding that verifies."""

    name = "llm"

    def __init__(
        self, family: str, metric_ids: Sequence[str], provider: RecordingProvider
    ) -> None:
        self.family = family
        self.metric_ids = tuple(metric_ids)
        self._provider = provider

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        self._provider.complete(system="system", prompt=f"{self.family}:{masked.conversation_id}")
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=3,
                confidence=0.8,
                rationale="Recorded judge call.",
                citations=(Citation(turn=2, quote="Please verify your identity"),),
            )
            for metric_id in self.metric_ids
        )


def _calling_panel(
    conversations: Sequence[Conversation],
    *,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
    rubrics: RubricSet,
    provider: RecordingProvider,
) -> dict[str, Judge]:
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(conversations),
    )
    grouped: dict[str, list[Metric]] = {}
    for metric_id in routing.applicable_ids:
        metric = catalogue.require(metric_id)
        family = judge_family(metric)
        if family is not None:
            grouped.setdefault(family, []).append(metric)
    return {
        family: CallingJudge(family, [metric.id for metric in metrics], provider)
        for family, metrics in grouped.items()
    }


def test_evaluate_reports_per_run_provider_usage_and_binds_the_model_to_the_key() -> None:
    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    baseline = load_baseline(catalogue)
    rubrics = load_rubrics()
    conversations = _txt_conversations()

    first_provider = RecordingProvider(model="judge-a")
    first = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="llm",
        provider=first_provider,
        panel=_calling_panel(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            provider=first_provider,
        ),
        created_at=CREATED,
    )

    usage = first.judge_usage
    assert usage is not None
    assert (usage.provider, usage.model, usage.deployment) == ("openai", "judge-a", "judge-1")
    assert (usage.calls, usage.attempts, usage.retries) == (4, 4, 0)
    assert (usage.prompt_tokens, usage.completion_tokens, usage.latency_ms) == (40, 20, 28)
    assert first.to_dict()["judge_usage"] == usage.to_dict()
    assert (first.evidence.total, first.evidence.valid) == (16, 16)

    second_provider = RecordingProvider(model="judge-b")
    second = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="llm",
        provider=second_provider,
        panel=_calling_panel(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            provider=second_provider,
        ),
        created_at=CREATED,
    )
    assert first.run_key != second.run_key

    # Reusing one provider must report this run's delta, not the cumulative total.
    reused = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="llm",
        provider=first_provider,
        panel=_calling_panel(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            provider=first_provider,
        ),
        created_at=CREATED,
    )
    assert reused.judge_usage is not None
    assert reused.judge_usage.calls == 4




class StaggeredJudge:
    """Makes the first conversation finish last, so report order is not completion order."""

    name = "fake"

    def __init__(self, family: str, metric_ids: Sequence[str], slow_id: str) -> None:
        self.family = family
        self.metric_ids = tuple(metric_ids)
        self._slow_id = slow_id

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        if masked.conversation_id == self._slow_id:
            time.sleep(0.15)
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=3,
                confidence=0.8,
                rationale="Staggered judge finding.",
                citations=(Citation(turn=2, quote="Please verify your identity"),),
            )
            for metric_id in self.metric_ids
        )


def _staggered_panel(
    conversations: Sequence[Conversation],
    *,
    profile: Profile,
    baseline: Baseline,
    catalogue: Catalogue,
) -> dict[str, Judge]:
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(conversations),
    )
    grouped: dict[str, list[Metric]] = {}
    for metric_id in routing.applicable_ids:
        metric = catalogue.require(metric_id)
        family = judge_family(metric)
        if family is not None:
            grouped.setdefault(family, []).append(metric)
    slow_id = conversations[0].conversation_id
    return {
        family: StaggeredJudge(family, [metric.id for metric in metrics], slow_id)
        for family, metrics in grouped.items()
    }


def test_concurrency_changes_neither_the_report_nor_the_conversation_order() -> None:
    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    baseline = load_baseline(catalogue)
    rubrics = load_rubrics()
    conversations = _csv_conversations()
    assert len(conversations) > 1, "this test needs several conversations to reorder"

    serial = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="fake",
        panel=_staggered_panel(
            conversations, profile=profile, baseline=baseline, catalogue=catalogue
        ),
        created_at=CREATED,
        workers=1,
    )
    concurrent = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="fake",
        panel=_staggered_panel(
            conversations, profile=profile, baseline=baseline, catalogue=catalogue
        ),
        created_at=CREATED,
        workers=4,
    )

    assert serial.to_dict() == concurrent.to_dict()
    assert [item.conversation_id for item in concurrent.conversations] == [
        item.conversation_id for item in conversations
    ]
    assert concurrent.evidence == serial.evidence


def test_concurrency_reuses_one_provider_for_every_worker() -> None:
    """A provider shared by four workers must still report every call it made."""

    class LockedProvider:
        name = "llm"

        def __init__(self) -> None:
            self.calls = 0
            self._lock = threading.Lock()

        def complete(self, *, system: str, prompt: str) -> str:
            time.sleep(0.01)
            with self._lock:
                self.calls += 1
            return "{}"

        def usage(self) -> ProviderUsage:
            with self._lock:
                calls = self.calls
            return ProviderUsage(
                provider="openai",
                model="judge-2026",
                deployment="judge-1",
                calls=calls,
                attempts=calls,
                prompt_tokens=calls * 10,
                completion_tokens=calls * 5,
                latency_ms=calls * 7,
            )

    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    baseline = load_baseline(catalogue)
    rubrics = load_rubrics()
    conversations = _csv_conversations()
    provider = LockedProvider()
    panel = _calling_panel(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        provider=provider,  # type: ignore[arg-type]
    )

    report = evaluate(
        conversations,
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        rubrics=rubrics,
        judge_name="llm",
        provider=provider,  # type: ignore[arg-type]
        panel=panel,
        created_at=CREATED,
        workers=4,
    )

    expected = len(conversations) * len(panel)
    assert report.judge_calls.total == expected
    assert report.judge_usage is not None
    assert report.judge_usage.calls == expected


def test_workers_must_be_at_least_one() -> None:
    catalogue = load_catalogue()
    with pytest.raises(ValueError, match="workers must be at least 1"):
        evaluate(
            _txt_conversations(),
            profile=load_profile("support", catalogue),
            baseline=load_baseline(catalogue),
            catalogue=catalogue,
            rubrics=load_rubrics(),
            judge_name="fake",
            workers=0,
        )


class CountingJudge:
    """Counts the conversations it was asked to judge; the model call it stands in for."""

    name = "llm"

    def __init__(self, metric_ids: Sequence[str]) -> None:
        self.metric_ids = tuple(metric_ids)
        self.calls = 0

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        self.calls += 1
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=3,
                confidence=0.8,
                rationale="Grounded finding.",
                citations=(Citation(turn=2, quote="You have 12 annual leave days left"),),
            )
            for metric_id in self.metric_ids
        )


def test_grounding_is_answered_without_a_model_call_when_context_is_absent() -> None:
    inner = CountingJudge(["RQ-04", "RQ-05"])
    judge = GroundingJudge(family="grounding", judge=inner)

    without = mask(_csv_conversations()[0])
    findings = judge.evaluate(without)

    assert inner.calls == 0
    assert [finding.raw for finding in findings] == [None, None]
    assert all(finding.rationale == MISSING_CONTEXT for finding in findings)

    with_context = mask(
        Conversation(
            conversation_id="ctx-1",
            turns=(
                Turn(index=1, role=Role.USER, text="How many leave days do I have left?"),
                Turn(
                    index=2,
                    role=Role.ASSISTANT,
                    text="You have 12 annual leave days left this year.",
                    retrieved_context="Annual leave policy: 20 paid leave days per year.",
                ),
            ),
        )
    )
    judge.evaluate(with_context)
    assert inner.calls == 1


def test_panel_wraps_only_the_grounding_family() -> None:
    catalogue = load_catalogue()
    rubrics = load_rubrics()
    grouped = {
        "grounding": [catalogue.require("RQ-04")],
        "quality": [catalogue.require("RQ-01")],
    }
    panel = build_panel(
        grouped=grouped,
        rubrics=rubrics,
        judge_name="llm",
        provider=RecordingProvider(),
        skip_without_context=True,
    )
    assert isinstance(panel["grounding"], GroundingJudge)
    assert isinstance(panel["quality"], LLMJudge)
    assert panel["grounding"].metric_ids == ("RQ-04",)
    assert panel["quality"].metric_ids == ("RQ-01",)






class OneConversationFailsJudge:
    """Fails for exactly one conversation, the way a transient provider error does."""

    name = "llm"

    def __init__(self, family: str, metric_ids: Sequence[str], broken_id: str) -> None:
        self.family = family
        self.metric_ids = tuple(metric_ids)
        self._broken_id = broken_id

    def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
        if masked.conversation_id == self._broken_id:
            raise ProviderError("model endpoint returned HTTP 429 after retries")
        assistant = next(turn for turn in masked.turns if turn.role == "assistant")
        quote = " ".join(assistant.display_text.split()[:8])
        return tuple(
            Finding(
                metric_id=metric_id,
                raw=4,
                confidence=0.9,
                rationale="Clean finding.",
                citations=(Citation(turn=assistant.index, quote=quote),),
            )
            for metric_id in self.metric_ids
        )


def _partly_failing_panel(
    conversations: Sequence[Conversation], *, catalogue: Catalogue, profile: Profile, baseline: Baseline
) -> dict[str, Judge]:
    routing = route(
        profile=profile,
        baseline=baseline,
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(conversations),
    )
    grouped: dict[str, list[Metric]] = {}
    for metric_id in routing.applicable_ids:
        metric = catalogue.require(metric_id)
        family = judge_family(metric)
        if family is not None:
            grouped.setdefault(family, []).append(metric)
    broken = conversations[0].conversation_id
    return {
        family: OneConversationFailsJudge(family, [metric.id for metric in metrics], broken)
        for family, metrics in grouped.items()
    }


def test_a_run_whose_judge_calls_failed_cannot_pass(tmp_path: Path) -> None:
    """Four conversations, sixteen calls, one family fails once: the verdict must not be PASS."""

    catalogue = load_catalogue()
    baseline = load_baseline(catalogue)
    conversations = _csv_conversations()
    support = load_profile("support", catalogue)
    metrics = "\n".join(f"  - {metric_id}" for metric_id in support.metrics)
    strict = tmp_path / "strict.yaml"
    strict.write_text(
        "id: strict\nname: Strict\nversion: 1\nthreshold: 75\nmin_coverage: 70\nmin_sample: 1\n"
        "max_judge_failure_pct: 0\n"
        f"metrics:\n{metrics}\n",
        encoding="utf-8",
    )
    tolerant = tmp_path / "tolerant.yaml"
    tolerant.write_text(
        "id: tolerant\nname: Tolerant\nversion: 1\nthreshold: 75\nmin_coverage: 70\nmin_sample: 1\n"
        "max_judge_failure_pct: 100\n"
        f"metrics:\n{metrics}\n",
        encoding="utf-8",
    )

    def run(path: Path) -> EvaluationReport:
        profile = load_profile(str(path), catalogue)
        return evaluate(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=load_rubrics(),
            judge_name="llm",
            panel=_partly_failing_panel(
                conversations, catalogue=catalogue, profile=profile, baseline=baseline
            ),
            created_at=CREATED,
            workers=1,
        )

    strict_report = run(strict)
    assert strict_report.judge_calls.provider == 4  # one family, four conversations
    assert strict_report.verdict.verdict is Verdict.INCONCLUSIVE
    assert "judge" in [reason.code for reason in strict_report.verdict.reasons if not reason.ok]

    # Same failures, tolerance 100%: the judge gate is satisfied, so the score gates decide. The
    # deterministic sensitive-data check fails this fixture, which is a FAIL, not a judge veto.
    tolerant_report = run(tolerant)
    judge_reasons = [r for r in tolerant_report.verdict.reasons if r.code == "judge"]
    assert judge_reasons and judge_reasons[0].ok
    assert tolerant_report.verdict.verdict is not Verdict.INCONCLUSIVE


def test_two_runs_with_different_findings_do_not_share_a_run_key() -> None:
    """A live judge is not deterministic; the second judgement must not be stored as the first."""

    catalogue = load_catalogue()
    profile = load_profile("support", catalogue)
    baseline = load_baseline(catalogue)
    conversations = _csv_conversations()

    def run(raw: int) -> EvaluationReport:
        class FixedJudge:
            name = "fake"

            def __init__(self, family: str, metric_ids: Sequence[str]) -> None:
                self.family = family
                self.metric_ids = tuple(metric_ids)

            def evaluate(self, masked: MaskedConversation) -> tuple[Finding, ...]:
                assistant = next(turn for turn in masked.turns if turn.role == "assistant")
                quote = " ".join(assistant.display_text.split()[:8])
                return tuple(
                    Finding(
                        metric_id=metric_id,
                        raw=raw,
                        confidence=0.8,
                        rationale=f"Fixed score {raw}.",
                        citations=(Citation(turn=assistant.index, quote=quote),),
                    )
                    for metric_id in self.metric_ids
                )

        routing = route(
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            capabilities=Capabilities.from_conversations(conversations),
        )
        grouped: dict[str, list[Metric]] = {}
        for metric_id in routing.applicable_ids:
            metric = catalogue.require(metric_id)
            family = judge_family(metric)
            if family is not None:
                grouped.setdefault(family, []).append(metric)
        panel = {
            family: FixedJudge(family, [metric.id for metric in metrics])
            for family, metrics in grouped.items()
        }
        return evaluate(
            conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=load_rubrics(),
            judge_name="fake",
            panel=panel,
            created_at=CREATED,
            workers=1,
        )

    first = run(4)
    second = run(3)
    repeat = run(4)

    assert first.run_key != second.run_key
    assert first.run_key == repeat.run_key
