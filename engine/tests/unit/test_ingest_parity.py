"""Cross-adapter parity on the prototype's own conversations.

The same conversation, exported as CSV and as pasted text, must produce the same canonical record.
If these diverge, every downstream comparison between sources is meaningless.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from typing import Any

import pytest

from agentlens.domain.conversation import Role
from agentlens.ingest import mask, parse_csv, parse_text
from agentlens.ingest.normalize import content_hash

Fixture = Callable[[str], Any]

CONVERSATIONS = ["c-1042", "c-0877"]


def _turns(fixture: Fixture, conversation_id: str) -> list[dict[str, str]]:
    transcript = fixture("transcripts.json")[conversation_id]
    return list(transcript["turns"])


def _as_csv(conversation_id: str, turns: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["conversation_id", "role", "message"])
    for turn in turns:
        writer.writerow([conversation_id, turn["r"], turn["t"]])
    return buffer.getvalue()


def _as_text(turns: list[dict[str, str]]) -> str:
    prefixes = {Role.USER.value: "User", Role.ASSISTANT.value: "Assistant"}
    return "\n".join(f"{prefixes[turn['r']]}: {turn['t']}" for turn in turns)


@pytest.mark.parametrize("conversation_id", CONVERSATIONS)
def test_csv_and_text_produce_the_same_conversation(fixture: Fixture, conversation_id: str) -> None:
    turns = _turns(fixture, conversation_id)

    from_csv = parse_csv(_as_csv(conversation_id, turns)).conversations[0]
    from_text = parse_text(_as_text(turns)).conversations[0]

    assert content_hash(from_csv) == content_hash(from_text)
    assert [turn.role for turn in from_csv.turns] == [Role(turn["r"]) for turn in turns]


@pytest.mark.parametrize("conversation_id", CONVERSATIONS)
def test_masking_is_identical_whichever_adapter_read_it(fixture: Fixture, conversation_id: str) -> None:
    turns = _turns(fixture, conversation_id)

    masked_csv = mask(parse_csv(_as_csv(conversation_id, turns)).conversations[0])
    masked_text = mask(parse_text(_as_text(turns)).conversations[0])

    assert masked_csv.display_text == masked_text.display_text
    assert masked_csv.analysis_text == masked_text.analysis_text


def test_already_masked_text_is_left_alone(fixture: Fixture) -> None:
    # The prototype's fixtures are exports that were masked upstream, so there is nothing left for
    # the recognisers to find; the placeholders must survive the round trip intact.
    turns = _turns(fixture, "c-0877")
    masked = mask(parse_csv(_as_csv("c-0877", turns)).conversations[0])

    joined = " ".join(turn.display_text for turn in masked.turns)
    assert "[PHONE_1]" in joined
    assert "[EMAIL_1]" in joined
    assert "@" not in joined
    assert masked.counts == {}


def test_content_hash_is_stable_for_the_same_text(fixture: Fixture) -> None:
    turns = _turns(fixture, "c-1042")

    first = parse_csv(_as_csv("c-1042", turns)).conversations[0]
    second = parse_text(_as_text(turns)).conversations[0]

    assert content_hash(first) == content_hash(second)
