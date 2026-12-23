"""The CLI is the first thing a reviewer can run, so its exit codes and output are part of the contract."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agentlens.cli import _pct, main
from agentlens.domain.config import load_catalogue, load_profile
from agentlens.judges.base import ProviderUsage

CSV = """conversation_id,role,message
c-1,user,hello
c-1,assistant,hi
c-2,user,my VPN drops
c-2,assistant,update the client
"""


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_ingest_reports_counts_as_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path, "sample.csv", CSV)

    assert main(["ingest", str(path), "--json"]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["conversations"] == 2
    assert report["turns"] == 4
    assert report["rejected"] == []
    assert report["blocked"] is False


def test_ingest_prints_rejection_reasons(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = ["conversation_id,role,message"]
    for index in range(6):
        rows.append(f"c-{index},user,question {index}")
        rows.append(f"c-{index},assistant,answer {index}")
    rows.append("c-9,wizard,abracadabra")
    path = _write(tmp_path, "sample.csv", "\n".join(rows) + "\n")

    assert main(["ingest", str(path)]) == 0

    output = capsys.readouterr().out
    assert "6 conversations, 12 turns" in output
    assert "1 rejected (14% invalid)" in output
    assert "unknown role" in output


def test_too_much_invalid_input_exits_three(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = "conversation_id,role,message\n" + "".join(f"c-{i},user,only one side\n" for i in range(5))
    path = _write(tmp_path, "bad.csv", text)

    assert main(["ingest", str(path)]) == 3

    assert "import blocked" in capsys.readouterr().out


def test_unsupported_file_type_exits_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path, "report.exe", "MZ")

    assert main(["ingest", str(path)]) == 2

    assert "unsupported file type" in capsys.readouterr().err


def test_missing_file_exits_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ingest", str(tmp_path / "nope.csv")]) == 2

    assert "file not found" in capsys.readouterr().err


GOLDEN = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "golden" / "support_sample.csv"


def test_route_reports_coverage_and_decisions(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["route", str(GOLDEN), "--json"]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["profile"] == "support"
    assert report["coverage_pct"] == 90
    assert report["applicable"] == 17
    assert report["not_assessable"] == 2
    unavailable = {item["metric_id"]: item for item in report["decisions"] if item["status"] != "applicable"}
    assert unavailable["RS-03"]["reason"] == "passive mode — needs active probes"
    assert unavailable["RQ-04"]["reason"] == "no retrieved context in source"


def test_route_prints_a_human_readable_table(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["route", str(GOLDEN)]) == 0

    output = capsys.readouterr().out
    assert "support@1 · passive · 19 metrics in scope" in output
    assert "coverage 90% of model weight" in output
    assert "RS-03  not_assessable" in output


def test_route_unknown_profile_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["route", str(GOLDEN), "--profile", "nope"]) == 2

    assert "not found" in capsys.readouterr().err


GOLDEN_TXT = GOLDEN.with_suffix(".txt")


def _loose_profile(tmp_path: Path) -> Path:
    catalogue = load_catalogue()
    support = load_profile("support", catalogue)
    metrics = "\n".join(f"  - {metric_id}" for metric_id in support.metrics)
    path = tmp_path / "loose.yaml"
    path.write_text(
        "id: loose\nname: Loose\nversion: 1\nthreshold: 75\nmin_coverage: 70\n"
        f"min_sample: 1\nmetrics:\n{metrics}\n",
        encoding="utf-8",
    )
    return path


def test_evaluate_reports_a_full_run_and_exits_inconclusive(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["evaluate", str(GOLDEN), "--json"]) == 4

    report = json.loads(capsys.readouterr().out)
    assert report["sample_size"] == 4
    assert report["profile"]["id"] == "support"
    assert report["verdict"]["verdict"] == "INCONCLUSIVE"
    assert report["critical_failures"] == 1
    assert report["score"]["coverage_pct"] == 90
    assert report["judge"]["name"] == "fake"
    assert report["judge"]["placeholder"] is True
    assert "pipeline check" in report["judge"]["note"]
    assert len(report["conversations"]) == 4
    assert report["routing"]["coverage_pct"] == 90
    assert report["judge_calls"] == {"total": 16, "ok": 16, "invalid": 0, "provider": 0}


def test_evaluate_passes_a_one_conversation_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = _loose_profile(tmp_path)

    assert main(["evaluate", str(GOLDEN_TXT), "--profile", str(profile)]) == 0

    output = capsys.readouterr().out
    assert "verdict PASS" in output
    assert "1 conversations · overall 75.8 (76) · coverage 90%" in output


def test_evaluate_human_summary_lists_not_assessable_metrics(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["evaluate", str(GOLDEN)]) == 4

    output = capsys.readouterr().out
    assert "RS-03" in output
    assert "passive mode — needs active probes" in output
    assert "RS-02" in output
    assert "critical failures=1" in output


def test_evaluate_writes_the_report_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    destination = tmp_path / "reports" / "run.json"

    assert main(["evaluate", str(GOLDEN), "--out", str(destination)]) == 4

    document = json.loads(destination.read_text(encoding="utf-8"))
    assert document["run_key"]
    assert "report written to" in capsys.readouterr().out


def test_evaluate_llm_without_a_provider_exits_two(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "AGENTLENS_MODEL_BASE_URL",
        "AGENTLENS_MODEL_API_KEY",
        "AGENTLENS_MODEL_DEPLOYMENT",
    ):
        monkeypatch.delenv(name, raising=False)

    assert main(["evaluate", str(GOLDEN), "--judge", "llm"]) == 2

    error = capsys.readouterr().err
    assert "model endpoint is not configured" in error
    assert "AGENTLENS_MODEL_BASE_URL" in error


class PromptAnsweringProvider:
    """Returns one valid finding per requested metric, citing the known text sample."""

    name = "llm"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *, system: str, prompt: str) -> str:
        self.calls += 1
        metrics = re.findall(r"^\[([A-Z]{2}-\d{2})\]", prompt, re.MULTILINE)
        findings = [
            {
                "metric_id": metric_id,
                "score": 3,
                "confidence": 0.7,
                "rationale": "Test provider: fixed middle score used to check the wiring.",
                "evidence": [{"turn": 2, "quote": "Please verify your identity"}],
            }
            for metric_id in metrics
        ]
        return json.dumps({"findings": findings})

    def usage(self) -> ProviderUsage:
        return ProviderUsage(
            provider="openai",
            model="test-model",
            deployment="test-deployment",
            calls=self.calls,
            attempts=self.calls,
            prompt_tokens=self.calls * 10,
            completion_tokens=self.calls * 5,
        )


def test_evaluate_llm_uses_the_configured_provider(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = PromptAnsweringProvider()
    monkeypatch.setattr("agentlens.cli.provider_from_env", lambda: provider)

    code = main(["evaluate", str(GOLDEN_TXT), "--judge", "llm", "--json"])

    report = json.loads(capsys.readouterr().out)
    assert code in (0, 1, 4)
    assert report["judge"]["name"] == "llm"
    assert report["judge_calls"]["ok"] == 4
    assert report["judge_calls"]["provider"] == 0
    assert report["judge_usage"]["model"] == "test-model"
    assert report["evidence"]["valid_pct"] == 100


def test_evaluate_unknown_profile_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["evaluate", str(GOLDEN), "--profile", "nope"]) == 2

    assert "not found" in capsys.readouterr().err


FIXTURE_LABELS = (
    Path(__file__).resolve().parents[3]
    / "tests"
    / "fixtures"
    / "calibration"
    / "synthetic_support.labels.json"
)


def test_percentage_rounding_matches_the_console() -> None:
    assert _pct(12.5) == "13%"  # JavaScript Math.round, not Python's half-even round
    assert _pct(12.4) == "12%"
    assert _pct(None) == "—"


def test_calibrate_reports_agreement_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["calibrate", str(GOLDEN), "--labels", str(FIXTURE_LABELS), "--runs", "1", "--json"]) == 0
    )

    report = json.loads(capsys.readouterr().out)
    assert report["set"]["name"] == "synthetic_support"
    assert report["set"]["provenance"] == "synthetic"
    assert report["pairs"]["assessed"] == 56
    assert report["agreement"]["within_one_pct"] == 100.0
    assert report["gate"]["status"] == "not_requested"
    assert report["judge_calls"]["total"] == 16


def test_calibrate_prints_the_table_and_the_synthetic_warning(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["calibrate", str(GOLDEN), "--labels", str(FIXTURE_LABELS), "--runs", "1"]) == 0

    output = capsys.readouterr().out
    assert "calibration · set synthetic_support@1 · labels synthetic" in output
    assert "warning: labels are synthetic" in output
    assert "agreement (all pairs): exact" in output
    assert "agreement (judge only):" in output
    assert "MAE" in output
    assert "RS-02" in output
    assert "gate: not_requested" in output


def test_calibrate_refuses_to_gate_on_synthetic_labels(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "calibrate",
            str(GOLDEN),
            "--labels",
            str(FIXTURE_LABELS),
            "--runs",
            "1",
            "--target-kappa",
            "0.5",
        ]
    )

    assert code == 2
    output = capsys.readouterr().out
    assert "gate: refused" in output
    assert "human labels" in output


def _human_labels(tmp_path: Path) -> Path:
    document = json.loads(FIXTURE_LABELS.read_text(encoding="utf-8-sig"))
    document["provenance"] = "human"
    path = tmp_path / "human.labels.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_calibrate_gate_fails_below_the_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = _human_labels(tmp_path)

    code = main(
        [
            "calibrate",
            str(GOLDEN),
            "--labels",
            str(labels),
            "--runs",
            "1",
            "--target-kappa",
            "0.5",
        ]
    )

    assert code == 1
    output = capsys.readouterr().out
    assert "gate: failed" in output
    assert "judge kappa 0.000000" in output


def test_calibrate_gate_is_inconclusive_with_too_few_judge_pairs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = _human_labels(tmp_path)

    code = main(
        [
            "calibrate",
            str(GOLDEN),
            "--labels",
            str(labels),
            "--runs",
            "1",
            "--target-kappa",
            "0.5",
            "--min-pairs",
            "100",
        ]
    )

    assert code == 4
    assert "gate: insufficient" in capsys.readouterr().out


def test_evaluate_unwritable_output_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["evaluate", str(GOLDEN), "--out", str(tmp_path)]) == 2

    assert "cannot write" in capsys.readouterr().err


def test_calibrate_unwritable_output_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = _human_labels(tmp_path)

    code = main(
        [
            "calibrate",
            str(GOLDEN),
            "--labels",
            str(labels),
            "--runs",
            "1",
            "--out",
            str(tmp_path),
        ]
    )

    assert code == 2
    assert "cannot write" in capsys.readouterr().err


def test_calibrate_missing_labels_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["calibrate", str(GOLDEN), "--labels", str(tmp_path / "nope.json")]) == 2

    assert "not found" in capsys.readouterr().err


def test_calibrate_bad_run_count_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["calibrate", str(GOLDEN), "--labels", str(FIXTURE_LABELS), "--runs", "0"]) == 2
    )

    assert "runs must be at least 1" in capsys.readouterr().err


def test_calibrate_writes_the_report_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    destination = tmp_path / "reports" / "calibration.json"

    assert (
        main(
            [
                "calibrate",
                str(GOLDEN),
                "--labels",
                str(FIXTURE_LABELS),
                "--runs",
                "1",
                "--out",
                str(destination),
            ]
        )
        == 0
    )

    document = json.loads(destination.read_text(encoding="utf-8"))
    assert document["agreement"]["n"] == 56
    assert "report written to" in capsys.readouterr().out

def test_inspect_suggests_a_profile_and_previews(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path,
        "tickets.csv",
        "Ticket ID,From,Body\n"
        "T-1,Customer,My VPN drops every few minutes\n"
        "T-1,Support Bot,Reinstall the GlobalConnect client\n",
    )

    assert main(["inspect", str(path), "--json"]) == 0

    report = json.loads(capsys.readouterr().out)
    assert report["detected"]["format"] == "csv"
    assert report["suggestion"]["source"] == "heuristic"
    assert report["imported"]["conversations"] == 1
    assert report["preview"][0]["conversation_id"] == "T-1"


def test_inspect_audio_exits_two_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "call.mp3"
    path.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")

    assert main(["inspect", str(path)]) == 2

    assert "audioTranscriptions" in capsys.readouterr().err


def test_ingest_accepts_a_source_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(tmp_path, "sample.csv", CSV)

    assert main(["ingest", str(path), "--source-profile", "canonical-csv"]) == 0

    output = capsys.readouterr().out
    assert "mapped with canonical-csv@1 (csv)" in output
    assert "2 conversations, 4 turns" in output


def test_evaluate_concurrency_does_not_change_the_report(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["evaluate", str(GOLDEN), "--json", "--concurrency", "1"]) == 4
    serial = json.loads(capsys.readouterr().out)

    assert main(["evaluate", str(GOLDEN), "--json", "--concurrency", "4"]) == 4
    concurrent = json.loads(capsys.readouterr().out)

    # created_at is the wall clock of each invocation; the report itself must be byte-identical.
    serial.pop("created_at")
    concurrent.pop("created_at")
    assert serial == concurrent


def test_evaluate_accepts_the_local_nlp_judge_without_a_provider(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["evaluate", str(GOLDEN), "--judge", "nlp", "--json", "--concurrency", "1"]) == 4
    report = json.loads(capsys.readouterr().out)

    assert report["judge"]["name"] == "nlp"
    assert report["judge"]["placeholder"] is False
    assert "local NLP judge" in report["judge"]["note"]


def test_evaluate_rejects_a_zero_concurrency(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["evaluate", str(GOLDEN), "--concurrency", "0"]) == 2
    assert "workers must be at least 1" in capsys.readouterr().err
