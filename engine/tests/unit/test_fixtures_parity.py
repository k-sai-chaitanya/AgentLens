"""Fixture parity: the engine is its own contract.

The checked-in generated fixtures must satisfy three things: routing the sources through the
engine reproduces `expected_routing.json` exactly, the CSV and JSON adapters route the same
scenario identically, and the generator reproduces the checked-in files byte for byte — so a
fixture can never claim a capability the engine cannot derive.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.domain.conversation import Conversation
from agentlens.fixtures import DEFAULT_SEED, SCENARIOS, generate
from agentlens.ingest.csv_ import parse_csv
from agentlens.ingest.json_ import parse_json
from agentlens.pipeline.router import Capabilities, Mode, route

GENERATED = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "generated"


def _conversations(scenario: str, name: str) -> tuple[Conversation, ...]:
    text = (GENERATED / scenario / name).read_text(encoding="utf-8")
    if name.endswith(".csv"):
        return parse_csv(text, source_ref=name).conversations
    return parse_json(text, source_ref=name).conversations


def _routing(scenario: str, name: str) -> dict[str, object]:
    catalogue = load_catalogue()

    result = route(
        profile=load_profile("support", catalogue),
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(_conversations(scenario, name), mode=Mode.PASSIVE),
    )
    return result.to_dict()


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_checked_in_routing_is_what_the_engine_computes(scenario: str) -> None:
    expected = json.loads((GENERATED / scenario / "expected_routing.json").read_text(encoding="utf-8"))

    assert _routing(scenario, "conversations.json") == expected


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_csv_and_json_route_identically(scenario: str) -> None:
    assert _routing(scenario, "sample.csv") == _routing(scenario, "conversations.json")


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_generator_reproduces_the_checked_in_files(scenario: str) -> None:
    generated = generate(scenario)

    for name, content in generated.files.items():
        assert (GENERATED / scenario / name).read_text(encoding="utf-8") == content


def test_two_runs_with_the_same_seed_are_byte_identical() -> None:
    assert generate("rag", DEFAULT_SEED) == generate("rag", DEFAULT_SEED)


def test_a_different_seed_is_a_different_but_reproducible_batch() -> None:
    first = generate("rag", seed=7)
    second = generate("rag", seed=7)

    assert first.files["conversations.json"] == second.files["conversations.json"]
    assert "rag-7-01" in first.files["conversations.json"]
    assert "rag-2026" not in first.files["conversations.json"]
