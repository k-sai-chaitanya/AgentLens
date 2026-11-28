"""Optional source data: carried through the adapters, rejected honestly when malformed."""

from __future__ import annotations

import json
from pathlib import Path

from agentlens.domain.conversation import SourceKind
from agentlens.ingest import parse_csv, parse_json, parse_text

CSV = (
    "conversation_id,role,message,agent_id,agent_version,intent,retrieved_context,latency_ms,tokens\n"
    "c-9,user,Is the warranty five years?,it-helpdesk,1.5,support,,,\n"
    "c-9,assistant,The powertrain is covered for five years.,it-helpdesk,1.5,support,"
    "Policy manual: the powertrain warranty is five years.,420,310\n"
)


def test_csv_carries_optional_turn_fields() -> None:
    result = parse_csv(CSV)

    conversation = result.conversations[0]
    turn = conversation.turns[1]

    assert turn.retrieved_context == "Policy manual: the powertrain warranty is five years."
    assert turn.latency_ms == 420
    assert turn.tokens == 310
    assert conversation.turns[0].retrieved_context is None
    assert conversation.turns[0].latency_ms is None
    assert conversation.source is SourceKind.UPLOAD


def test_csv_rejects_a_malformed_numeric_cell_with_a_reason() -> None:
    text = (
        "conversation_id,role,message,latency_ms\n"
        "c-1,user,Is the warranty five years?,420\n"
        "c-1,assistant,The powertrain is covered for five years.,380\n"
        "c-9,user,The VPN keeps dropping,fast\n"
    )

    result = parse_csv(text)

    # Only the row with the malformed cell is rejected; the other conversation imports as before.
    assert result.conversation_count == 1
    assert result.conversations[0].conversation_id == "c-1"
    assert len(result.rejected) == 1
    assert "not a whole number" in result.rejected[0].reason
    assert result.rejected[0].source_line == 4


def test_csv_user_feedback_column_is_read() -> None:
    text = (
        "conversation_id,role,message,user_feedback\n"
        "c-9,user,VPN keeps dropping,resolved\n"
        "c-9,assistant,Reinstall the client,\n"
    )

    conversation = parse_csv(text).conversations[0]

    assert conversation.feedback == "resolved"


def test_json_carries_conversation_level_fields() -> None:
    document = {
        "conversations": [
            {
                "conversation_id": "p-1",
                "source": "platform",
                "platform_run_id": "run-77",
                "platform_trace_id": "trace-77",
                "feedback": "resolved",
                "reference_answer": "Five years or one hundred thousand kilometres.",
                "started_at": "2026-01-05T09:00:00+00:00",
                "messages": [
                    {"role": "user", "content": "Is the warranty five years?"},
                    {
                        "role": "assistant",
                        "content": "The powertrain is covered for five years.",
                        "retrieved_context": "Policy manual: the powertrain warranty is five years.",
                        "latency_ms": 420,
                        "tokens": 310,
                    },
                ],
            }
        ]
    }

    conversation = parse_json(json.dumps(document)).conversations[0]

    assert conversation.source is SourceKind.PLATFORM
    assert conversation.platform_run_id == "run-77"
    assert conversation.platform_trace_id == "trace-77"
    assert conversation.feedback == "resolved"
    assert conversation.reference_answer == "Five years or one hundred thousand kilometres."
    assert conversation.started_at == "2026-01-05T09:00:00+00:00"
    assert conversation.turns[1].retrieved_context is not None
    assert conversation.turns[1].latency_ms == 420
    assert conversation.turns[1].tokens == 310


def test_json_rejects_an_unknown_source_with_a_reason() -> None:
    document = {
        "conversations": [
            {
                "conversation_id": "p-1",
                "source": "telex",
                "messages": [
                    {"role": "user", "content": "hello"},
                    {"role": "assistant", "content": "hi there"},
                ],
            }
        ]
    }

    result = parse_json(json.dumps(document))

    assert result.conversations == ()
    assert "unknown source" in result.rejected[0].reason


def test_json_rejects_a_non_numeric_latency_with_a_reason() -> None:
    document = {
        "conversations": [
            {
                "conversation_id": "p-1",
                "messages": [
                    {"role": "user", "content": "hello"},
                    {"role": "assistant", "content": "hi there", "latency_ms": "fast"},
                ],
            }
        ]
    }

    result = parse_json(json.dumps(document))

    assert result.conversations == ()
    assert "not a whole number" in result.rejected[0].reason


def test_pasted_text_is_a_paste_and_uploads_default_to_upload() -> None:
    pasted = parse_text("User: hello\nAssistant: hi there").conversations[0]
    csv_text = "conversation_id,role,message\n" "c-1,user,hello\n" "c-1,assistant,hi there"
    uploaded = parse_csv(csv_text).conversations[0]

    assert pasted.source is SourceKind.PASTE
    assert uploaded.source is SourceKind.UPLOAD


def test_legacy_golden_csv_stays_feedback_free() -> None:
    golden = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "golden" / "support_sample.csv"

    conversations = parse_csv(golden.read_text(encoding="utf-8-sig")).conversations

    assert conversations, "the golden sample must still import"
    for conversation in conversations:
        assert conversation.feedback is None
        assert all(turn.retrieved_context is None for turn in conversation.turns)
