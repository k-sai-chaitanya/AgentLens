"""The model may suggest a profile; code validates it and the caller decides whether to apply it."""

from __future__ import annotations

import json

import pytest

from agentlens.ingest.mapping import suggest_with_model
from agentlens.ingest.mask import mask_text
from agentlens.ingest.parse import parse_with_profile
from agentlens.ingest.report import IngestError

SAMPLE = (
    "conversation_id,role,message\n"
    "c-1,user,My email is user@example.com and my VPN drops\n"
    "c-1,assistant,Reinstall the GlobalConnect client\n"
)


class FakeProvider:
    name = "fake"

    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def complete(self, *, system: str, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.response


class SequenceProvider(FakeProvider):
    def __init__(self, responses: list[str]) -> None:
        super().__init__("")
        self.responses = responses

    def complete(self, *, system: str, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.responses[min(len(self.prompts) - 1, len(self.responses) - 1)]


def _document():
    from agentlens.ingest.decode import decode_document

    return decode_document(SAMPLE.encode("utf-8"), name="sample.csv").document


def test_the_sample_is_masked_before_it_reaches_the_model() -> None:
    provider = FakeProvider(
        json.dumps(
            {
                "id": "model-table",
                "version": 1,
                "mode": "table",
                "group_by": "conversation_id",
                "fields": {
                    "conversation_id": {"column": "conversation_id"},
                    "role": {"column": "role"},
                    "text": {"column": "message"},
                },
                "confidence": 0.9,
                "evidence": ["header row"],
            }
        )
    )

    suggestion = suggest_with_model(_document(), provider)

    prompt = provider.prompts[0]
    assert "user@example.com" not in prompt
    assert "<EMAIL_1>" in prompt
    assert suggestion.source == "model"
    assert suggestion.confidence == 0.9
    assert suggestion.profile.id == "model-table"

    # The returned profile is usable, but the function itself never applies it.
    result = parse_with_profile(name="sample.csv", profile=suggestion.profile, data=SAMPLE.encode())
    assert result.conversation_count == 1


def test_a_non_json_response_is_refused() -> None:
    with pytest.raises(IngestError, match="no JSON object"):
        suggest_with_model(_document(), FakeProvider("I think this is a CSV."))


def test_a_profile_with_an_unknown_transform_is_refused_after_one_repair() -> None:
    provider = FakeProvider(
        json.dumps(
            {
                "id": "bad",
                "version": 1,
                "mode": "table",
                "fields": {
                    "conversation_id": {"column": "conversation_id"},
                    "role": {"column": "role"},
                    "text": {"column": "message", "transform": "exec"},
                },
            }
        )
    )

    with pytest.raises(IngestError, match="still invalid"):
        suggest_with_model(_document(), provider)
    assert len(provider.prompts) == 2


def test_a_rejected_role_map_is_repaired_once_with_the_validation_error() -> None:
    invalid = {
        "id": "model-table",
        "version": 1,
        "mode": "table",
        "group_by": "conversation_id",
        "fields": {
            "conversation_id": {"column": "conversation_id"},
            "role": {"column": "role"},
            "text": {"column": "message"},
        },
        "role_map": {"Support Bot": "Support Bot"},
    }
    valid = {**invalid, "role_map": {"Support Bot": "assistant"}}
    provider = SequenceProvider([json.dumps(invalid), json.dumps(valid)])

    suggestion = suggest_with_model(_document(), provider)

    assert len(provider.prompts) == 2
    assert "REJECTED" in provider.prompts[1]
    assert suggestion.profile.role_map["Support Bot"] == "assistant"


def test_masking_keeps_the_same_ordinal_for_the_same_value() -> None:
    display, analysis, counts = mask_text("user@example.com and user@example.com")

    assert display == "[EMAIL_1] and [EMAIL_1]"
    assert analysis == "<EMAIL_1> and <EMAIL_1>"
    assert counts == {"EMAIL": 2}
