"""CSV import: real quoting, alias mapping, per-row rejection reasons."""

from __future__ import annotations

import pytest

from agentlens.ingest import IngestError, parse_csv

SAMPLE = """conversation_id,speaker,text,agent_version
c-1,User,"Hello, I need help with my laptop",1.4
c-1,Assistant,"Sure. What happens when you boot?",1.4
c-2,Customer,My VPN drops every few minutes,1.4
c-2,Agent,Try updating the client first,1.4
"""


def test_groups_rows_and_preserves_quoted_commas() -> None:
    result = parse_csv(SAMPLE, source_ref="november.csv")

    assert result.conversation_count == 2
    first, second = result.conversations
    assert first.conversation_id == "c-1"
    assert first.turns[0].text == "Hello, I need help with my laptop"
    assert first.agent_version == "1.4"
    assert [turn.index for turn in first.turns] == [1, 2]
    assert second.conversation_id == "c-2"


def test_alias_headers_are_accepted() -> None:
    text = """conv_id,role,message
c-9,user,hello
c-9,assistant,hi there
"""

    result = parse_csv(text)

    assert result.conversation_count == 1
    assert result.conversations[0].conversation_id == "c-9"


def test_utf8_bom_is_tolerated() -> None:
    result = parse_csv("\ufeff" + SAMPLE)

    assert result.conversation_count == 2


def test_unknown_role_rejects_only_that_row() -> None:
    text = """conversation_id,role,message
c-1,user,hello
c-1,wizard,abracadabra
c-1,assistant,hi
"""

    result = parse_csv(text)

    assert result.conversation_count == 1
    assert result.turn_count == 2
    assert "unknown role" in result.rejected[0].reason
    assert result.rejected[0].source_line == 3


def test_missing_required_columns_is_a_file_level_error() -> None:
    with pytest.raises(IngestError, match="missing required columns: message"):
        parse_csv("conversation_id,role\nc-1,user\n")


def test_ragged_row_is_rejected_with_its_line() -> None:
    text = """conversation_id,role,message
c-1,user,hello
c-1,assistant,hi,extra
"""

    result = parse_csv(text)

    assert result.conversation_count == 0
    assert any("fields" in rejection.reason for rejection in result.rejected)


def test_empty_message_is_rejected() -> None:
    text = """conversation_id,role,message
c-1,user,hello
c-1,assistant,
"""

    result = parse_csv(text)

    assert result.conversation_count == 0
    assert any("empty message" in rejection.reason for rejection in result.rejected)


def test_identical_content_under_two_ids_is_deduplicated() -> None:
    text = """conversation_id,role,message
c-1,user,hello
c-1,assistant,hi
c-2,user,hello
c-2,assistant,hi
"""

    result = parse_csv(text)

    assert result.conversation_count == 1
    assert any("duplicate" in rejection.reason for rejection in result.rejected)


TRANSCRIPT_EXPORT = """Transcript 01  |  2026-09-01  09:54:18 IST  |  Interested + Frustrated  |  Hindi,,,,,,
,,,,,,
Interaction ID,20260901/7e3d8198-09:54:18-6e7c8326,,,,,,
Date,2026-09-01,,,,,,
Lead Tag,Interested,,,,,,
Sentiment,Frustrated,,,,,,
,,,,,,
Turn,Time,Speaker,Lang,State,Content (original),English
1,00:00,Bot,Hindi,start,"नमस्ते, मैं मारुति से बोल रही हूँ","Hello, I am calling from Maruti"
2,00:06,Customer,UNKNOWN,start,"हाँ, बोलिए","Yes, go ahead"
3,00:13,Bot,Hindi,start,"क्या मैं Nowshath जी से बात कर रही हूँ?","Am I speaking with Nowshath?"
4,00:20,Customer,UNKNOWN,start,,"Yes"
"""


def test_transcript_export_is_converted_to_the_canonical_model() -> None:
    result = parse_csv(TRANSCRIPT_EXPORT, source_ref="sheet1.csv")

    assert result.conversation_count == 1
    conversation = result.conversations[0]
    assert conversation.conversation_id == "20260901-7e3d8198-09:54:18-6e7c8326"
    assert [turn.role.value for turn in conversation.turns] == [
        "assistant",
        "user",
        "assistant",
        "user",
    ]
    assert [turn.index for turn in conversation.turns] == [1, 2, 3, 4]
    assert conversation.turns[0].text.startswith("नमस्ते")
    assert conversation.metadata["Lead Tag"] == "Interested"


def test_transcript_export_uses_the_english_column_when_the_original_is_empty() -> None:
    result = parse_csv(TRANSCRIPT_EXPORT, source_ref="sheet1.csv")

    assert result.conversations[0].turns[-1].text == "Yes"


def test_two_transcripts_in_one_export_become_two_conversations() -> None:
    second = TRANSCRIPT_EXPORT.replace("Transcript 01", "Transcript 02").replace(
        "20260901/7e3d8198-09:54:18-6e7c8326", "20260901/11111111-10:00:00-22222222"
    ).replace("नमस्ते, मैं मारुति से बोल रही हूँ", "दूसरी बातचीत")

    result = parse_csv(TRANSCRIPT_EXPORT + second, source_ref="two.csv")

    assert result.conversation_count == 2
    assert [conversation.conversation_id for conversation in result.conversations] == [
        "20260901-7e3d8198-09:54:18-6e7c8326",
        "20260901-11111111-10:00:00-22222222",
    ]


def test_transcript_export_rejects_an_unknown_speaker() -> None:
    text = TRANSCRIPT_EXPORT.replace("2,00:06,Customer", "2,00:06,Wizard")

    result = parse_csv(text, source_ref="sheet1.csv")

    assert result.conversation_count == 1
    assert any("unknown role" in rejection.reason for rejection in result.rejected)


def test_a_header_without_transcript_columns_is_still_a_file_level_error() -> None:
    with pytest.raises(IngestError, match="missing required columns: message"):
        parse_csv("conversation_id,turn,speaker\nc-1,1,Bot\n")
