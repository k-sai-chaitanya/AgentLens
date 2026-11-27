"""The release verdict: PASS, FAIL or INCONCLUSIVE, with the reasons a reader can check.

Precedence is deliberate. An under-covered or under-sampled run is INCONCLUSIVE even if the
average looks good, because a number nobody can trust must not become a release decision. A
confirmed critical failure fails the run whatever the average says.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from agentlens.domain.scoring import round_half_up

PASS_THRESHOLD: float = 75.0
MIN_COVERAGE: int = 70
MIN_SAMPLE: int = 30


class Verdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class Reason:
    """One line of the verdict panel. `ok` drives the green/red marker in the UI."""

    code: str
    ok: bool
    text: str


@dataclass(frozen=True, slots=True)
class VerdictResult:
    verdict: Verdict
    reasons: tuple[Reason, ...]

    @property
    def passed(self) -> bool:
        return self.verdict is Verdict.PASS

    def to_dict(self) -> dict[str, object]:
        """The verdict block the CLI and the console both render."""
        return {
            "verdict": self.verdict.value,
            "reasons": [
                {"code": reason.code, "ok": reason.ok, "text": reason.text} for reason in self.reasons
            ],
        }


def _threshold_text(threshold: float) -> str:
    return str(int(threshold)) if float(threshold).is_integer() else f"{threshold:g}"


def decide(
    *,
    overall: float,
    coverage_pct: int,
    critical_failures: int,
    sample_size: int,
    threshold: float = PASS_THRESHOLD,
    min_coverage: int = MIN_COVERAGE,
    min_sample: int = MIN_SAMPLE,
) -> VerdictResult:
    """Decide a run's verdict from its scores and gates.

    Args:
        overall: weighted score on the 0-100 scale.
        coverage_pct: scored dimension weight as a percentage of the full model weight.
        critical_failures: confirmed critical findings. Candidates still in review do not count.
        sample_size: conversations in the run.
        threshold: pass mark for the overall score.
        min_coverage: below this the verdict is INCONCLUSIVE.
        min_sample: below this the verdict is INCONCLUSIVE.

    Raises:
        ValueError: for negative counts or coverage outside 0-100.
    """
    if not 0 <= coverage_pct <= 100:
        raise ValueError(f"coverage_pct must be 0-100, got {coverage_pct}")
    if critical_failures < 0 or sample_size < 0:
        raise ValueError("critical_failures and sample_size cannot be negative")

    overall_ok = overall >= threshold
    coverage_ok = coverage_pct >= min_coverage
    sample_ok = sample_size >= min_sample
    critical_ok = critical_failures == 0

    reasons = (
        Reason(
            "overall",
            overall_ok,
            f"Overall score {round_half_up(overall)} {'≥' if overall_ok else '<'} "
            f"pass threshold {_threshold_text(threshold)}",
        ),
        Reason(
            "critical",
            critical_ok,
            "No confirmed critical failures"
            if critical_ok
            else f"{critical_failures} confirmed critical failure{'s' if critical_failures != 1 else ''}",
        ),
        Reason(
            "coverage",
            coverage_ok,
            f"Coverage {coverage_pct}% {'≥' if coverage_ok else '<'} {min_coverage}% of model weight",
        ),
        Reason(
            "sample",
            sample_ok,
            f"Sample {sample_size} {'≥' if sample_ok else '<'} {min_sample} conversations",
        ),
    )

    if not coverage_ok or not sample_ok:
        verdict = Verdict.INCONCLUSIVE
    elif not critical_ok or not overall_ok:
        verdict = Verdict.FAIL
    else:
        verdict = Verdict.PASS

    return VerdictResult(verdict=verdict, reasons=reasons)
