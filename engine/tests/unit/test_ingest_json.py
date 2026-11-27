"""JSON and JSONL import against the shapes the platform and exports actually produce."""

from __future__ import annotations

import json

import pytest

from agentlens.ingest import IngestError, parse_json, parse_jsonl


def test_canonical_conversations_object() -> None:
    document = {
        "conversations": [
            {
                "conversation_id": "c-1",
                "agent_id": "it-helpdesk",
                "agent_version": "1.5",
                "intent": "password_reset",
                "messages": [
                    {"role": "user", "content": "I cannot log in"},
                    {"role": "assistant", "content": "Let's verify your identity"},
                ],
            }
        ]
    }

    result = parse_json(json.dumps(document))

    assert result.conversation_count == 1
    conversation = result.conversations[0]
    assert conversation.agent_id == "it-helpdesk"
    assert conversation.intent == "password_reset"


def test_bare_messages_array_is_one_conversation() -> None:
    messages = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]

    result = parse_json(json.dumps(messages), source_ref="messages.json")

    assert result.conversation_count == 1
    assert result.conversations[0].conversation_id == "messages.json#1"


def test_content_parts_are_joined() -> None:
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "hello "}, {"type": "text", "text": "world"}]},
        {"role": "assistant", "text": "hi"},
    ]

    result = parse_json(json.dumps({"messages": messages}))

    assert result.conversations[0].turns[0].text == "hello world"


def test_unknown_role_rejects_the_conversation() -> None:
    document = {
        "conversations": [
            {
                "conversation_id": "c-1",
                "messages": [{"role": "user", "content": "hi"}, {"role": "wizard", "content": "spell"}],
            }
        ]
    }

    result = parse_json(json.dumps(document))

    assert result.conversation_count == 0
    assert "unknown role" in result.rejected[0].reason


def test_invalid_json_is_a_file_level_error() -> None:
    with pytest.raises(IngestError, match="invalid JSON at line 1"):
        parse_json('{"conversations": [')


def test_unrecognised_shape_is_refused() -> None:
    with pytest.raises(IngestError, match="must contain"):
        parse_json('{"rows": []}')


def test_jsonl_one_conversation_per_line_and_bad_lines_reported() -> None:
    first = {
        "conversation_id": "c-1",
        "messages": [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ],
    }
    second = {
        "messages": [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
        ]
    }
    text = "\n".join([json.dumps(first), "{not json", json.dumps(second)])

    result = parse_jsonl(text)

    assert result.conversation_count == 2
    assert len(result.rejected) == 1
    assert result.rejected[0].source_line == 2
