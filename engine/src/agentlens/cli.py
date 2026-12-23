"""Command line entry point.

`ingest` prints the import report; `route` shows what a source can support before a run; `evaluate`
runs passive evaluation end to end; `calibrate` compares the judge with human labels; `fixtures`
writes the engine-generated fixture batch. Exit codes are part of the contract: 0 PASS (or a
report with no gate), 1 FAIL, 2 error, 3 import blocked, 4 INCONCLUSIVE (too little data to
decide).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from agentlens import __version__
from agentlens.domain.config import ConfigurationError, load_baseline, load_catalogue, load_profile
from agentlens.domain.labels import load_labelled_set
from agentlens.domain.rubric import load_rubrics
from agentlens.domain.scoring import round_half_up
from agentlens.domain.verdict import Verdict
from agentlens.fixtures import DEFAULT_SEED, SCENARIOS, write_scenario
from agentlens.ingest import (
    ImportResult,
    IngestError,
    Limits,
    parse_csv,
    parse_json,
    parse_jsonl,
    parse_text,
    parse_xlsx,
)
from agentlens.ingest.parse import inspect_document, parse_document, parse_with_profile
from agentlens.judges.base import JudgeError, ModelProvider
from agentlens.judges.panel import JUDGE_NAMES
from agentlens.judges.provider_openai import provider_from_env
from agentlens.pipeline.calibration import (
    DEFAULT_MIN_PAIRS,
    DEFAULT_RUNS,
    GATE_FAILED,
    GATE_INSUFFICIENT,
    GATE_REFUSED,
    CalibrationReport,
    calibrate,
)
from agentlens.pipeline.evaluate import DEFAULT_WORKERS, EvaluationReport, evaluate
from agentlens.pipeline.router import Capabilities, Mode, RoutingResult, route

_PARSERS: dict[str, Callable[..., ImportResult]] = {
    ".txt": parse_text,
    ".csv": parse_csv,
    ".json": parse_json,
    ".jsonl": parse_jsonl,
}

#: Binary sources take a path instead of text, so they cannot come through `_PARSERS`.
_BINARY_PARSERS: dict[str, Callable[..., ImportResult]] = {
    ".xlsx": parse_xlsx,
}

_ACCEPTED = ", ".join(
    sorted(
        {
            *_PARSERS,
            *_BINARY_PARSERS,
            ".pdf",
            ".docx",
            ".tsv",
            ".mp3",
            ".wav",
            ".m4a",
            ".mp4",
        }
    )
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentlens",
        description="AgentLens — evaluation engine for conversational agents",
    )
    parser.add_argument("--version", action="version", version=f"agentlens {__version__}")
    commands = parser.add_subparsers(dest="command")

    ingest = commands.add_parser("ingest", help="parse a conversation file and print the import report")
    ingest.add_argument("file", type=Path, help=".txt, .csv, .json, .jsonl, .xlsx, .pdf or .docx")
    ingest.add_argument("--json", action="store_true", help="print the report as JSON")
    ingest.add_argument(
        "--source-profile",
        default=None,
        help="source mapping profile id or YAML/JSON path; 'auto' infers one, omitted uses the "
        "legacy adapter for the original five formats",
    )
    ingest.add_argument("--max-conversations", type=int, default=Limits().max_conversations)

    inspect = commands.add_parser(
        "inspect",
        help="detect a file's format, extract it and preview the suggested mapping",
    )
    inspect.add_argument("file", type=Path, help="any accepted input file")
    inspect.add_argument("--json", action="store_true", help="print the inspection as JSON")
    inspect.add_argument(
        "--suggest",
        action="store_true",
        help="ask the configured model for a profile (uses a masked sample; requires model config)",
    )
    inspect.add_argument(
        "--source-profile",
        default=None,
        help="apply this source profile instead of the suggestion",
    )
    inspect.add_argument("--max-conversations", type=int, default=Limits().max_conversations)

    route_parser = commands.add_parser("route", help="show what a source can support under a profile")
    route_parser.add_argument("file", type=Path, help=".txt, .csv, .json, .jsonl or .xlsx")
    route_parser.add_argument("--profile", default="support", help="profile id or path to a YAML file")
    route_parser.add_argument("--mode", choices=[Mode.PASSIVE.value, Mode.ACTIVE.value], default="passive")
    route_parser.add_argument("--json", action="store_true", help="print the routing result as JSON")

    evaluate_parser = commands.add_parser("evaluate", help="run passive evaluation and print a scorecard")
    evaluate_parser.add_argument("file", type=Path, help=".txt, .csv, .json, .jsonl or .xlsx")
    evaluate_parser.add_argument("--profile", default="support", help="profile id or path to a YAML file")
    evaluate_parser.add_argument(
        "--judge",
        choices=list(JUDGE_NAMES),
        default="fake",
        help=(
            "judge panel: fake (constant placeholder), nlp (local text analysis, no model) "
            "or llm (needs a configured provider)"
        ),
    )
    evaluate_parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    evaluate_parser.add_argument("--out", type=Path, help="write the full report to this JSON file")
    evaluate_parser.add_argument("--max-conversations", type=int, default=Limits().max_conversations)
    evaluate_parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"conversations judged at once (default {DEFAULT_WORKERS}); 1 is strictly serial",
    )

    calibrate_parser = commands.add_parser(
        "calibrate", help="compare judge scores with a human-labelled set"
    )
    calibrate_parser.add_argument("file", type=Path, help=".txt, .csv, .json, .jsonl or .xlsx")
    calibrate_parser.add_argument("--labels", type=Path, required=True, help="labelled set JSON")
    calibrate_parser.add_argument("--profile", default="support", help="profile id or path to a YAML file")
    calibrate_parser.add_argument(
        "--judge",
        choices=list(JUDGE_NAMES),
        default="fake",
        help=(
            "judge panel: fake (constant placeholder), nlp (local text analysis, no model) "
            "or llm (needs a configured provider)"
        ),
    )
    calibrate_parser.add_argument(
        "--runs",
        type=int,
        default=DEFAULT_RUNS,
        help=f"repeat the evaluation N times to measure judge noise (default {DEFAULT_RUNS})",
    )
    calibrate_parser.add_argument(
        "--target-kappa",
        type=float,
        default=None,
        help="release bar; omitted means report only, because the target is a product decision",
    )
    calibrate_parser.add_argument(
        "--min-pairs",
        type=int,
        default=DEFAULT_MIN_PAIRS,
        help="judge-scored pairs needed to decide",
    )
    calibrate_parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    calibrate_parser.add_argument("--out", type=Path, help="write the full report to this JSON file")
    calibrate_parser.add_argument("--max-conversations", type=int, default=Limits().max_conversations)

    fixtures_parser = commands.add_parser(
        "fixtures", help="write the engine-generated fixture batch for one scenario"
    )
    fixtures_parser.add_argument(
        "--run",
        choices=SCENARIOS,
        required=True,
        help="scenario to generate: the sources plus the routing the engine computes over them",
    )
    fixtures_parser.add_argument(
        "--out",
        type=Path,
        default=Path("tests") / "fixtures" / "generated",
        help="directory that receives one subdirectory per scenario",
    )
    fixtures_parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"generation seed that tags the conversation ids (default {DEFAULT_SEED})",
    )
    return parser


def _write_json(path: Path, document: Mapping[str, object]) -> bool:
    """Write a report file, reporting an I/O failure as an error rather than as a failed verdict."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot write {path}: {exc}", file=sys.stderr)
        return False
    return True


def _report(result: ImportResult) -> dict[str, object]:
    return {
        "conversations": result.conversation_count,
        "turns": result.turn_count,
        "rejected": [{"line": item.source_line, "reason": item.reason} for item in result.rejected],
        "invalid_ratio": round(result.invalid_ratio, 4),
        "blocked": result.blocked,
        "profile_id": result.profile_id,
        "mapping_version": result.mapping_version,
        "source_format": result.source_format,
        "warnings": list(result.warnings),
    }


_TEXT_SUFFIXES = {".txt", ".csv", ".tsv", ".json", ".jsonl", ".md", ".log"}
_AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".mp4"}
_INGEST_SUFFIXES = set(_PARSERS) | set(_BINARY_PARSERS) | {".pdf", ".docx", ".tsv"} | _AUDIO_SUFFIXES


def _ingest(path: Path, limits: Limits, source_profile: str | None = None) -> ImportResult:
    if not path.is_file():
        raise IngestError(f"file not found: {path}")
    suffix = path.suffix.lower()
    if suffix not in _INGEST_SUFFIXES:
        raise IngestError(
            f"unsupported file type {path.suffix or '(none)'!r}; accepted: {_ACCEPTED}"
        )
    if suffix not in _AUDIO_SUFFIXES and path.stat().st_size > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")

    data = path.read_bytes()
    text = data.decode("utf-8-sig") if suffix in _TEXT_SUFFIXES else None
    return parse_document(
        name=path.name,
        text=text,
        data=data,
        profile=source_profile,
        limits=limits,
        auto=source_profile is None,
    )


def _cmd_ingest(args: argparse.Namespace) -> int:
    limits = Limits(max_conversations=args.max_conversations)
    try:
        result = _ingest(args.file, limits, args.source_profile)
    except (IngestError, ConfigurationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(_report(result), indent=2))
        return 0

    if result.profile_id is not None:
        print(f"mapped with {result.profile_id}@{result.mapping_version} ({result.source_format})")
    for warning in result.warnings:
        print(f"warning: {warning}")
    print(f"{result.conversation_count} conversations, {result.turn_count} turns")
    if result.rejected:
        print(f"{len(result.rejected)} rejected ({result.invalid_ratio:.0%} invalid)")
        for item in result.rejected[:20]:
            where = f"line {item.source_line}: " if item.source_line else ""
            print(f"  - {where}{item.reason}")
        if len(result.rejected) > 20:
            print(f"  … and {len(result.rejected) - 20} more")
    if result.blocked:
        print("import blocked: more than 20% of records are invalid")
        return 3
    return 0


def _cmd_route(args: argparse.Namespace) -> int:
    try:
        imported = _ingest(args.file, Limits())
        catalogue = load_catalogue()
        profile = load_profile(args.profile, catalogue)
        baseline = load_baseline(catalogue)
        capabilities = Capabilities.from_conversations(imported.conversations, mode=Mode(args.mode))
        if args.mode == Mode.ACTIVE.value:
            capabilities = replace(capabilities, active=True)
        routing = route(profile=profile, baseline=baseline, catalogue=catalogue, capabilities=capabilities)
    except (IngestError, ConfigurationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(_routing_report(routing), indent=2))
        return 0

    if imported.blocked:
        print(f"warning: {len(imported.rejected)} records were rejected; routing covers the valid ones")
    print(
        f"{routing.profile_id}@{routing.profile_version} · {routing.mode.value} · "
        f"{len(routing.decisions)} metrics in scope"
    )
    print(
        f"{len(routing.applicable_ids)} applicable · {len(routing.not_assessable)} not assessable · "
        f"{len(routing.kpi_only)} kpi only"
    )
    print(f"coverage {routing.coverage_pct}% of model weight")
    print(
        f"judges per conversation: {len(routing.judge_families)} "
        f"({', '.join(routing.judge_families) or 'none'}) · "
        f"estimated {routing.estimate_calls_per_conversation():.1f} model calls"
    )
    print()
    for decision in routing.decisions:
        print(f"  {decision.metric_id:6} {decision.status.value:16} {decision.reason}")
    return 3 if imported.blocked else 0


def _routing_report(routing: RoutingResult) -> dict[str, object]:
    return routing.to_dict()


def _exit_code(verdict: Verdict) -> int:
    if verdict is Verdict.PASS:
        return 0
    if verdict is Verdict.FAIL:
        return 1
    return 4


def _provider_for(judge_name: str) -> ModelProvider | None:
    """Build the configured provider for `--judge llm`, or nothing for the local judges."""
    if judge_name in {"fake", "nlp"}:
        return None
    return provider_from_env()


def _print_report(report: EvaluationReport) -> None:
    print(
        f"run {report.run_key} · {report.profile_id}@{report.profile_version} · "
        f"{report.mode.value} · judge {report.judge_name}"
    )
    print(
        f"{report.sample_size} conversations · overall {report.scores.overall:.1f} "
        f"({report.scores.overall_rounded}) · coverage {report.scores.coverage_pct}% · "
        f"critical failures {report.critical_failures}"
    )
    print(f"verdict {report.verdict.verdict.value}")
    for reason in report.verdict.reasons:
        marker = "ok" if reason.ok else "  "
        print(f"  [{marker}] {reason.text}")
    if report.scores.dimensions:
        dims = " · ".join(
            f"{item.dimension.value} {item.score:.0f}" for item in report.scores.dimensions
        )
        print(f"dimensions: {dims}")
    print()
    for item in report.metrics:
        if item.status == "scored":
            assert item.score is not None
            print(
                f"  {item.metric_id:6} {item.name:36} {item.score:6.1f}  n={item.n_assessed} "
                f"conf={item.confidence:.2f}"
                + (f"  critical failures={item.confirmed_failures}" if item.confirmed_failures else "")
            )
        elif item.status == "kpi_only":
            print(f"  {item.metric_id:6} {item.name:36} {'KPI':>6}  {item.reasons[0]}")
        else:
            why = "; ".join(item.reasons)
            print(f"  {item.metric_id:6} {item.name:36} {'—':>6}  {why}")
    if report.judge_errors:
        print()
        print(f"judge errors ({len(report.judge_errors)} metrics affected):")
        for failure in report.judge_errors[:10]:
            print(f"  - {failure.metric_id}: {failure.reason}")
        if len(report.judge_errors) > 10:
            print(f"  … and {len(report.judge_errors) - 10} more")
    calls = report.judge_calls
    if calls.invalid or calls.provider:
        print()
        print(
            f"judge calls: {calls.total} · {calls.ok} valid · {calls.invalid} invalid "
            f"· {calls.provider} provider failures"
        )
    evidence = report.evidence
    if evidence.total:
        print()
        print(
            f"evidence: {evidence.valid}/{evidence.total} judge findings verified "
            f"({evidence.valid_pct}%)"
        )
    usage = report.judge_usage
    if usage is not None:
        cost = (
            ""
            if usage.estimated_cost_usd is None
            else f" · est. ${usage.estimated_cost_usd:.4f}"
        )
        print()
        print(
            f"judge usage: {usage.provider}/{usage.model} · {usage.calls} calls · "
            f"{usage.retries} retries · {usage.prompt_tokens} in / "
            f"{usage.completion_tokens} out tokens · {usage.latency_ms / 1000:.1f}s{cost}"
        )


def _cmd_evaluate(args: argparse.Namespace) -> int:
    try:
        imported = _ingest(args.file, Limits(max_conversations=args.max_conversations))
    except IngestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if imported.blocked:
        print("error: import blocked: more than 20% of records are invalid", file=sys.stderr)
        return 3
    if not imported.conversations:
        print("error: no valid conversations to evaluate", file=sys.stderr)
        return 2

    try:
        catalogue = load_catalogue()
        profile = load_profile(args.profile, catalogue)
        baseline = load_baseline(catalogue)
        rubrics = load_rubrics()
        provider = _provider_for(args.judge)
        report = evaluate(
            imported.conversations,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            judge_name=args.judge,
            provider=provider,
            workers=args.concurrency,
        )
    except (ConfigurationError, JudgeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    document = report.to_dict()
    if args.out is not None and not _write_json(args.out, document):
        return 2
    if args.json:
        print(json.dumps(document, indent=2))
    else:
        _print_report(report)
        if args.out is not None:
            print(f"\nreport written to {args.out}")
    return _exit_code(report.verdict.verdict)


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{round_half_up(value)}%"


def _kappa(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.2f}"


def _mae(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def _calibration_exit(report: CalibrationReport) -> int:
    if report.gate == GATE_FAILED:
        return 1
    if report.gate == GATE_REFUSED:
        return 2
    if report.gate == GATE_INSUFFICIENT:
        return 4
    return 0


def _print_calibration(report: CalibrationReport) -> None:
    print(
        f"calibration · set {report.set_name}@{report.set_version} · labels {report.provenance} · "
        f"profile {report.profile_id}@{report.profile_version} · judge {report.judge_name} · "
        f"runs {report.runs}"
    )
    if report.provenance != "human":
        print(
            f"warning: labels are {report.provenance}; this exercises the harness and is not "
            "evidence that the judge agrees with people"
        )
    print(
        f"{report.conversations_matched}/{report.conversations_labelled} labelled conversations "
        f"matched · {report.ratings_total} ratings · {report.pairs_assessed} scored pairs "
        f"({report.pairs_judge} judged, {report.pairs_code} from code)"
    )
    if report.pairs_out_of_scope or report.pairs_unassessable or report.unmatched_ratings:
        print(
            f"  out of scope {report.pairs_out_of_scope} · not assessable "
            f"{report.pairs_unassessable} · unmatched {report.unmatched_ratings}"
        )
    pooled = report.agreement
    judged = report.judge_agreement
    print(
        f"agreement (all pairs): exact {_pct(pooled.exact_pct)} · "
        f"within one {_pct(pooled.within_one_pct)} · MAE {_mae(pooled.mean_abs_error)} · "
        f"kappa {_kappa(pooled.kappa)}"
    )
    print(
        f"agreement (judge only): n={judged.n} · exact {_pct(judged.exact_pct)} · "
        f"within one {_pct(judged.within_one_pct)} · MAE {_mae(judged.mean_abs_error)} · "
        f"kappa {_kappa(judged.kappa)}"
        + (f" · {judged.note}" if judged.note else "")
    )
    calls = report.judge_calls
    print(
        f"evidence: {_pct(report.evidence_valid_pct)} of judged findings verified · "
        f"usable calls {_pct(report.usable_call_pct)} (schema {_pct(report.schema_valid_pct)} valid, "
        f"{calls.invalid} invalid, {calls.provider} provider failures)"
    )
    sd = "—" if report.overall_sd is None else f"{report.overall_sd:.2f}"
    print(
        f"run-to-run: overall mean {report.overall_mean:.2f} · SD {sd} · "
        f"range {report.overall_range:.2f}"
    )
    print()
    print("per metric: n = scored pairs, j = judged by a model · kappa = all pairs, judge = model only")
    for item in report.metrics:
        rate = item.agreement
        judgment = "—" if item.judge_assessed == 0 else _kappa(item.judge_agreement.kappa)
        print(
            f"  {item.metric_id:6} {item.name:30} n={item.assessed:<3} j={item.judge_assessed:<3} "
            f"exact {_pct(rate.exact_pct):>4} · w1 {_pct(rate.within_one_pct):>4} · "
            f"kappa {_kappa(rate.kappa)} · judge {judgment}"
            + (f"  ({rate.note})" if rate.note else "")
        )
    print()
    print(f"gate: {report.gate} — {report.gate_reason}")
    if report.unmatched_labels:
        print(f"unmatched labels: {', '.join(report.unmatched_labels[:10])}")


def _cmd_calibrate(args: argparse.Namespace) -> int:
    try:
        imported = _ingest(args.file, Limits(max_conversations=args.max_conversations))
    except IngestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if imported.blocked:
        print("error: import blocked: more than 20% of records are invalid", file=sys.stderr)
        return 3
    if not imported.conversations:
        print("error: no valid conversations to calibrate", file=sys.stderr)
        return 2

    try:
        catalogue = load_catalogue()
        profile = load_profile(args.profile, catalogue)
        baseline = load_baseline(catalogue)
        rubrics = load_rubrics()
        labels = load_labelled_set(args.labels, catalogue)
        provider = _provider_for(args.judge)
        report = calibrate(
            imported.conversations,
            labels=labels,
            profile=profile,
            baseline=baseline,
            catalogue=catalogue,
            rubrics=rubrics,
            judge_name=args.judge,
            provider=provider,
            runs=args.runs,
            target_kappa=args.target_kappa,
            min_pairs=args.min_pairs,
        )
    except (ConfigurationError, JudgeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    document = report.to_dict()
    if args.out is not None and not _write_json(args.out, document):
        return 2
    if args.json:
        print(json.dumps(document, indent=2))
    else:
        _print_calibration(report)
        if args.out is not None:
            print(f"\nreport written to {args.out}")
    return _calibration_exit(report)


def _cmd_inspect(args: argparse.Namespace) -> int:
    limits = Limits(max_conversations=args.max_conversations)
    path = args.file
    if not path.is_file():
        print(f"error: file not found: {path}", file=sys.stderr)
        return 2
    data = path.read_bytes()
    suffix = path.suffix.lower()
    text = (
        data.decode("utf-8-sig")
        if suffix in {".txt", ".csv", ".tsv", ".json", ".jsonl", ".md", ".log"}
        else None
    )
    imported: ImportResult | None
    try:
        if args.source_profile is not None:
            imported = parse_with_profile(
                name=path.name,
                profile=args.source_profile,
                text=text,
                data=data,
                limits=limits,
            )
            inspection = None
        else:
            provider = provider_from_env() if args.suggest else None
            inspection = inspect_document(
                name=path.name,
                text=text,
                data=data,
                provider=provider,
                use_model=args.suggest,
                limits=limits,
            )
            imported = inspection.imported
    except (IngestError, ConfigurationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        if inspection is not None:
            print(json.dumps(inspection.to_dict(), indent=2))
        elif imported is not None:
            print(json.dumps(_report(imported), indent=2))
        return 0 if imported is not None else 2

    if inspection is not None:
        detected = inspection.detected
        print(f"{path.name}: {detected.format} ({detected.confidence}) - {detected.reason}")
        print("extracted: " + json.dumps(inspection.document.to_summary()))
        for warning in inspection.warnings:
            print(f"warning: {warning}")
        if inspection.suggestion is not None:
            suggestion = inspection.suggestion
            print(
                f"suggested profile: {suggestion.profile.id} "
                f"({suggestion.source}, confidence {suggestion.confidence:.2f})"
            )
            for item in suggestion.evidence:
                print(f"  - {item}")
            print(json.dumps(suggestion.profile.to_dict(), indent=2))

    if imported is None:
        print("no conversations were mapped; supply --source-profile or fix the file")
        return 2
    print(
        f"mapped: {imported.conversation_count} conversations, {imported.turn_count} turns, "
        f"{len(imported.rejected)} rejected"
    )
    for conversation in imported.conversations[:2]:
        print(f"  {conversation.conversation_id}")
        for turn in conversation.turns[:6]:
            print(f"    {turn.index} {turn.role.value}: {turn.text[:120]}")
    return 0


def _cmd_fixtures(args: argparse.Namespace) -> int:
    try:
        generated = write_scenario(args.run, args.out, seed=args.seed)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"scenario {args.run} · seed {args.seed} · {len(generated.files)} files")
    for name in generated.files:
        print(f"  {args.out / args.run / name}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "ingest":
        return _cmd_ingest(args)
    if args.command == "inspect":
        return _cmd_inspect(args)
    if args.command == "route":
        return _cmd_route(args)
    if args.command == "evaluate":
        return _cmd_evaluate(args)
    if args.command == "calibrate":
        return _cmd_calibrate(args)
    if args.command == "fixtures":
        return _cmd_fixtures(args)

    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

