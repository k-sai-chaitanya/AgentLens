"""Declarative mapping: parity with the legacy adapter, odd headers, nested JSON, provenance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentlens.domain.config import ConfigurationError
from agentlens.ingest import parse_csv
from agentlens.ingest.mapping import load_profile, profile_from_dict
from agentlens.ingest.normalize import content_hash
from agentlens.ingest.parse import inspect_document, parse_with_profile
from agentlens.ingest.report import IngestError

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "fixtures" / "golden" / "support_sample.csv"

ODD = (
    "Ticket ID,From,Body,Sent At,Bot Version\n"
    "T-1,Customer,My VPN drops every few minutes,01/09/2026 09:54,2.1\n"
    "T-1,Support Bot,Reinstall the GlobalConnect client,01/09/2026 09:55,2.1\n"
    "T-1,Customer,That did not help,01/09/2026 09:56,2.1\n"
    "T-1,Support Bot,Please share the error code,01/09/2026 09:57,2.1\n"
)


def test_canonical_csv_mapping_matches_the_legacy_adapter() -> None:
    data = GOLDEN.read_bytes()

    legacy = parse_csv(data.decode("utf-8"), source_ref=GOLDEN.name)
    mapped = parse_with_profile(name=GOLDEN.name, profile="canonical-csv", data=data)

    assert mapped.conversation_count == legacy.conversation_count
    assert mapped.turn_count == legacy.turn_count
    assert [content_hash(item) for item in mapped.conversations] == [
        content_hash(item) for item in legacy.conversations
    ]
    assert mapped.profile_id == "canonical-csv"
    assert mapped.mapping_version == 1
    assert all(
        conversation.metadata["_mapping_profile"] == "canonical-csv"
        for conversation in mapped.conversations
    )


def test_odd_headers_are_suggested_and_mapped_with_roles_and_timestamps() -> None:
    inspection = inspect_document(name="tickets.csv", data=ODD.encode("utf-8"))

    assert inspection.suggestion is not None
    assert inspection.suggestion.source == "heuristic"
    assert inspection.suggestion.profile.mode == "table"
    assert inspection.suggestion.profile.role_map["Support Bot"] == "assistant"
    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1

    turns = inspection.imported.conversations[0].turns
    assert [turn.role.value for turn in turns] == ["user", "assistant", "user", "assistant"]
    assert turns[0].timestamp == "2026-09-01T09:54:00"
    assert turns[3].text == "Please share the error code"


def test_a_transcript_time_column_is_preserved_and_used_for_ordering() -> None:
    text = (
        "Turn,Speaker,Content,Time\n"
        "2,Support Bot,Reinstall the client,00:06\n"
        "1,Customer,My VPN drops,00:00\n"
    )

    inspection = inspect_document(name="transcript.csv", data=text.encode("utf-8"))

    assert inspection.suggestion is not None
    assert inspection.suggestion.profile.order_by == "Time"
    assert inspection.imported is not None
    assert [turn.timestamp for turn in inspection.imported.conversations[0].turns] == [
        "00:00",
        "00:06",
    ]


def test_a_generic_xlsx_falls_back_to_the_mapping_path() -> None:
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["Ticket", "From", "Body"])
    sheet.append(["T-1", "Customer", "My VPN drops"])
    sheet.append(["T-1", "Support Bot", "Reinstall the client"])
    buffer = BytesIO()
    book.save(buffer)

    from agentlens.ingest.parse import parse_document

    result = parse_document(name="generic.xlsx", data=buffer.getvalue(), auto=True)

    assert result.conversation_count == 1
    assert result.turn_count == 2
    assert result.profile_id == "suggested-table"


def test_tsv_without_a_profile_is_auto_detected_and_mapped() -> None:
    text = "conversation_id\trole\tmessage\nc-1\tuser\thello\nc-1\tassistant\thi there\n"

    from agentlens.ingest.parse import parse_document

    result = parse_document(name="sample.tsv", data=text.encode("utf-8"))

    assert result.conversation_count == 1
    assert result.conversations[0].conversation_id == "c-1"
    assert result.turn_count == 2


def test_a_table_without_a_conversation_column_is_one_conversation() -> None:
    text = "From,Body\nCustomer,My VPN drops\nSupport Bot,Reinstall the client\n"

    inspection = inspect_document(name="single.csv", data=text.encode("utf-8"))

    assert inspection.imported is not None
    assert inspection.imported.conversation_count == 1
    assert inspection.imported.turn_count == 2


def test_nested_json_is_mapped_with_paths() -> None:
    payload = {
        "data": {
            "sessions": [
                {
                    "id": "S-1",
                    "turns": [
                        {"speaker": "Customer", "message": "My VPN drops"},
                        {"speaker": "Support Bot", "message": "Reinstall the client"},
                    ],
                }
            ]
        }
    }
    profile = profile_from_dict(
        {
            "id": "nested-sessions",
            "version": 1,
            "mode": "json",
            "record_path": "data.sessions",
            "message_paths": ["turns"],
            "fields": {
                "conversation_id": {"path": "id"},
                "role": {
                    "path": "speaker",
                    "map": {"Customer": "user", "Support Bot": "assistant"},
                },
                "text": {"path": "message"},
            },
        }
    )

    result = parse_with_profile(
        name="nested.json", profile=profile, data=json.dumps(payload).encode("utf-8")
    )

    assert result.conversation_count == 1
    assert result.conversations[0].conversation_id == "S-1"
    assert [turn.role.value for turn in result.conversations[0].turns] == ["user", "assistant"]


def test_a_missing_required_column_is_a_profile_error_not_a_silent_drop() -> None:
    profile = profile_from_dict(
        {
            "id": "wrong-columns",
            "version": 1,
            "mode": "table",
            "fields": {
                "conversation_id": {"column": "conversation_id"},
                "role": {"column": "role"},
                "text": {"column": "does_not_exist"},
            },
        }
    )

    with pytest.raises(IngestError, match="was not found"):
        parse_with_profile(name="sample.csv", profile=profile, data=GOLDEN.read_bytes())


def test_an_unknown_transform_is_refused_at_load_time() -> None:
    with pytest.raises(ConfigurationError, match="unknown transform"):
        profile_from_dict(
            {
                "id": "bad-transform",
                "version": 1,
                "mode": "table",
                "fields": {
                    "conversation_id": {"column": "conversation_id"},
                    "role": {"column": "role"},
                    "text": {"column": "message", "transform": "eval"},
                },
            }
        )


def test_unknown_role_labels_reject_the_row_with_a_reason() -> None:
    text = (
        "conversation_id,role,message\n"
        "c-1,user,hello\n"
        "c-1,wizard,abracadabra\n"
        "c-1,assistant,hi there\n"
    )

    result = parse_with_profile(name="roles.csv", profile="canonical-csv", data=text.encode("utf-8"))

    assert result.conversation_count == 1
    assert any("unknown role" in item.reason for item in result.rejected)


def test_the_profile_is_loaded_by_id_or_path(tmp_path: Path) -> None:
    assert load_profile("canonical-csv").id == "canonical-csv"
    path = tmp_path / "profile.yaml"
    path.write_text(
        "id: tiny\nversion: 1\nmode: table\nfields:\n"
        "  conversation_id: conversation_id\n  role: role\n  text: message\n",
        encoding="utf-8",
    )
    assert load_profile(path).id == "tiny"
