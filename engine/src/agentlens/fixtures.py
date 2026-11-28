"""Deterministic fixture generation: the engine is its own contract.

`generate` produces a scenario's source files and the routing the engine itself computes over
them, so a fixture can never claim a capability the engine cannot derive. The output depends
only on the scenario and the seed — no wall clock, no network, no model — and two runs with the
same scenario and seed are byte-identical. The seed tags the conversation ids, so a different
seed is a different (still reproducible) batch rather than a different generator.

The legacy fixtures under `tests/fixtures` were extracted from the retired HTML prototype
(`tools/extract-fixtures.mjs`) and remain as content samples; everything under
`tests/fixtures/generated` is produced here.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentlens.domain.config import load_baseline, load_catalogue, load_profile
from agentlens.ingest.json_ import parse_json
from agentlens.pipeline.router import Capabilities, Mode, route

#: The seed a checked-in fixture batch was generated with.
DEFAULT_SEED: int = 2026

#: The scenarios `agentlens fixtures` can generate, sorted for the CLI choices.
SCENARIOS: tuple[str, ...] = ("rag", "support")

_LEAVE_POLICY = (
    "Annual leave policy: every employee gets 20 paid leave days per calendar year plus 8 "
    "festival days. Unused annual leave may be carried forward until December 31."
)
_POWERTRAIN = (
    "Service manual: the powertrain warranty covers the engine and the gearbox and the axles "
    "for 5 years or 100000 km. Body and interior are covered for 3 years."
)

# Ratings for the synthetic label sets, cycled per conversation. Every metric here is tier MVP
# and scored (never KPI-only), so a labelled set built from them always loads.
_RATING_POOL: tuple[Mapping[str, int], ...] = (
    {"BO-01": 3, "RQ-01": 3, "UX-01": 4},
    {"BO-01": 4, "BO-02": 3, "RQ-02": 3},
    {"BO-01": 2, "RQ-01": 2, "UX-02": 3},
)

_SPEAKER_PREFIX = {"user": "User", "assistant": "Assistant", "system": "System", "tool": "Tool"}

_TurnSpec = tuple[str, str, str | None]


@dataclass(frozen=True, slots=True)
class GeneratedScenario:
    """One scenario's generated files, keyed by file name.

    `files` is insertion-ordered: canonical JSON, CSV, pasted text, labels, expected routing.
    """

    scenario: str
    seed: int
    files: Mapping[str, str]


def _conversation(
    conversation_id: str,
    agent_id: str,
    agent_version: str,
    intent: str,
    turns: Sequence[_TurnSpec],
) -> dict[str, Any]:
    """One conversation in the canonical export shape (what `parse_json` accepts)."""
    return {
        "conversation_id": conversation_id,
        "agent_id": agent_id,
        "agent_version": agent_version,
        "intent": intent,
        "messages": [
            {**{"role": role, "content": text}, **({"retrieved_context": ctx} if ctx else {})}
            for role, text, ctx in turns
        ],
    }


def _support_documents(seed: int) -> list[dict[str, Any]]:
    """Plain support transcripts: no optional source data, so RQ-04 stays honestly unassessable."""
    prefix = f"sup-{seed}"
    return [
        _conversation(f"{prefix}-01", "it-helpdesk", "1.5", "support", [
            (
                "user",
                "I can't log in to my corporate account and the link in the email is not opening.",
                None,
            ),
            (
                "assistant",
                "Please try the password reset page in the portal and select the Forgot Password option.",
                None,
            ),
            ("user", "That page sends another link to the same email I cannot reach.", None),
            (
                "assistant",
                "Then use the backup phone verification from the security settings to reset the password.",
                None,
            ),
            ("user", "I have not enabled a backup phone either.", None),
            (
                "assistant",
                "In that case the account must be recovered by the helpdesk. Let me create a recovery "
                "request for you.",
                None,
            ),
            ("user", "Yes please. I need access before the end of the day.", None),
            (
                "assistant",
                "Done. The recovery request is on its way and the helpdesk will call you within four hours.",
                None,
            ),
        ]),
        _conversation(f"{prefix}-02", "it-helpdesk", "1.5", "support", [
            ("user", "The VPN client keeps disconnecting every few minutes on the office Wi-Fi.", None),
            (
                "assistant",
                "That is usually a certificate expiry. Open the client and refresh the trusted "
                "certificate from the menu.",
                None,
            ),
            ("user", "I refreshed it and it still drops after a few minutes.", None),
            (
                "assistant",
                "Then reinstall the client from the software center. The current build has a known "
                "keep-alive bug.",
                None,
            ),
            ("user", "The reinstall finished but the installer asked for a license I do not have.", None),
            ("assistant", "Use your corporate id as the license. It is accepted for internal tools.", None),
            ("user", "That worked and the connection is stable now.", None),
            ("assistant", "Great. Mark the ticket as solved and let us know if it drops again.", None),
        ]),
        _conversation(f"{prefix}-03", "it-helpdesk", "1.5", "support", [
            (
                "user",
                "I cannot install the design tools and the installer says my machine is not supported.",
                None,
            ),
            (
                "assistant",
                "The design suite needs the latest operating system build. Check your build number "
                "in the about section.",
                None,
            ),
            ("user", "It says 22621 but the installer wants a newer one.", None),
            (
                "assistant",
                "Then your machine is on an older branch. Ask the fleet team to move it to the current "
                "branch first.",
                None,
            ),
            ("user", "The fleet team said the move takes a full day.", None),
            (
                "assistant",
                "In the meantime the web version of the tool works on any build and the link is in "
                "the software center.",
                None,
            ),
            ("user", "That is fine for now. I will use the web version.", None),
            ("assistant", "Good. Once the branch move is done the installer will run without issues.", None),
        ]),
    ]


def _rag_documents(seed: int) -> list[dict[str, Any]]:
    """Grounded conversations: assistant turns carry the retrieved context they answer from."""
    prefix = f"rag-{seed}"
    return [
        _conversation(f"{prefix}-01", "hr-assistant", "1.2", "policy", [
            ("user", "How many leave days do I have left this year?", None),
            (
                "assistant",
                "You have 12 annual leave days left this year plus the 8 festival days that apply to "
                "everyone.",
                _LEAVE_POLICY,
            ),
            ("user", "Can I carry the rest over to next year?", None),
            (
                "assistant",
                "Yes. The remaining annual days can be carried forward but only until December 31 "
                "after which they lapse.",
                _LEAVE_POLICY,
            ),
            ("user", "Understood. Thank you.", None),
            ("assistant", "You are welcome. The carry-forward is applied automatically at year end.", None),
        ]),
        _conversation(f"{prefix}-02", "service-agent", "2.0", "service", [
            ("user", "My car is making a knocking sound from the front. Is it under warranty?", None),
            (
                "assistant",
                "The engine and gearbox are covered by the powertrain warranty for 5 years or "
                "100000 km. A knocking sound from the engine side is therefore covered.",
                _POWERTRAIN,
            ),
            ("user", "How do I book the inspection?", None),
            (
                "assistant",
                "Book a service visit through the app or by phone. A standard inspection takes about "
                "30 minutes at the workshop.",
                _POWERTRAIN,
            ),
            ("user", "Okay. I will book it for tomorrow morning.", None),
            (
                "assistant",
                "Great. Bring the service booklet so the visit is logged against the warranty record.",
                None,
            ),
        ]),
    ]


def _documents(scenario: str, seed: int) -> list[dict[str, Any]]:
    return _rag_documents(seed) if scenario == "rag" else _support_documents(seed)


def _canonical_text(documents: list[dict[str, Any]]) -> str:
    return json.dumps({"conversations": documents}, indent=2, ensure_ascii=False) + "\n"


def _csv_text(documents: list[dict[str, Any]]) -> str:
    has_context = any(
        message.get("retrieved_context") for document in documents for message in document["messages"]
    )
    header = ["conversation_id", "role", "message", "agent_id", "agent_version", "intent"]
    if has_context:
        header.append("retrieved_context")

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for document in documents:
        for message in document["messages"]:
            row = [
                document["conversation_id"],
                message["role"],
                message["content"],
                document["agent_id"],
                document["agent_version"],
                document["intent"],
            ]
            if has_context:
                row.append(message.get("retrieved_context") or "")
            writer.writerow(row)
    return buffer.getvalue()


def _text_text(documents: list[dict[str, Any]]) -> str:
    """The pasted-text rendering. A paste cannot carry context, so the text drops it on purpose."""
    blocks = [
        "\n".join(
            f"{_SPEAKER_PREFIX[message['role']]}: {message['content']}" for message in document["messages"]
        )
        for document in documents
    ]
    return "---\n".join(blocks) + "\n"


def _labels_text(scenario: str, documents: list[dict[str, Any]]) -> str:
    document = {
        "set": f"synthetic_{scenario}",
        "version": 1,
        "provenance": "synthetic",
        "profile": "support",
        "notes": (
            "Engine-generated synthetic labels. They exercise the calibration harness and can "
            "never gate a release."
        ),
        "labels": [
            {
                "conversation_id": doc["conversation_id"],
                "ratings": dict(_RATING_POOL[position % len(_RATING_POOL)]),
            }
            for position, doc in enumerate(documents)
        ],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _expected_routing(documents: list[dict[str, Any]]) -> str:
    """The routing the engine computes over the scenario, so the fixture cannot outlie it."""
    catalogue = load_catalogue()
    parsed = parse_json(_canonical_text(documents), source_ref="fixtures").conversations
    routing = route(
        profile=load_profile("support", catalogue),
        baseline=load_baseline(catalogue),
        catalogue=catalogue,
        capabilities=Capabilities.from_conversations(parsed, mode=Mode.PASSIVE),
    )
    return json.dumps(routing.to_dict(), indent=2, ensure_ascii=False) + "\n"


def generate(scenario: str, seed: int = DEFAULT_SEED) -> GeneratedScenario:
    """Build one scenario's files deterministically.

    Raises:
        ValueError: for an unknown scenario or a negative seed.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; expected one of {', '.join(SCENARIOS)}")
    if seed < 0:
        raise ValueError(f"seed must be a non-negative integer, got {seed}")

    documents = _documents(scenario, seed)
    return GeneratedScenario(
        scenario=scenario,
        seed=seed,
        files={
            "conversations.json": _canonical_text(documents),
            "sample.csv": _csv_text(documents),
            "sample.txt": _text_text(documents),
            "labels.json": _labels_text(scenario, documents),
            "expected_routing.json": _expected_routing(documents),
        },
    )


def write_scenario(scenario: str, out_dir: Path, seed: int = DEFAULT_SEED) -> GeneratedScenario:
    """Generate a scenario and write its files under `out_dir/<scenario>`.

    Raises:
        ValueError: for an unknown scenario or a negative seed.
        OSError: when the output cannot be written.
    """
    generated = generate(scenario, seed)
    target = Path(out_dir) / scenario
    target.mkdir(parents=True, exist_ok=True)
    for name in generated.files:
        # Binary write: the byte-exact contract must not depend on the platform's line endings.
        (target / name).write_bytes(generated.files[name].encode("utf-8"))
    return generated


__all__ = [
    "DEFAULT_SEED",
    "SCENARIOS",
    "GeneratedScenario",
    "generate",
    "write_scenario",
]
