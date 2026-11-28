"""JSON and JSONL import.

Accepted shapes:

* `{"conversations": [{...}, ...]}` — the canonical export shape;
* `{"messages": [...]}` or `{"turns": [...]}` — a single conversation;
* a bare array of message objects — a single conversation;
* an array of conversation objects;
* JSONL, one conversation (or message array) per line.
"""

from __future__ import annotations

import json
from typing import Any

from agentlens.domain.conversation import Role, SourceKind
from agentlens.ingest.build import PendingConversation, build_result
from agentlens.ingest.normalize import ParsedTurn
from agentlens.ingest.report import ImportResult, IngestError, Limits, Rejected
from agentlens.ingest.roles import resolve_role


def parse_json(
    text: str,
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult:
    """Parse a JSON document into conversations.

    Raises:
        IngestError: for invalid JSON, an unrecognised shape, or input over the size limit.
    """
    limits = limits or Limits()
    _check_size(text, limits)
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestError(f"invalid JSON at line {exc.lineno}: {exc.msg}") from exc

    objects = _conversation_objects(document)
    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    for position, obj in enumerate(objects, start=1):
        outcome = _parse_object(obj, f"{source_ref}#{position}")
        if isinstance(outcome, str):
            rejected.append(Rejected(outcome))
            continue
        pending.append(outcome)

    result = build_result(pending, source_ref=source_ref, limits=limits)
    return ImportResult(conversations=result.conversations, rejected=tuple(rejected) + result.rejected)


def parse_jsonl(
    text: str,
    *,
    source_ref: str = "upload",
    limits: Limits | None = None,
) -> ImportResult:
    """Parse newline-delimited JSON, one conversation per line."""
    limits = limits or Limits()
    _check_size(text, limits)

    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            document = json.loads(line)
        except json.JSONDecodeError as exc:
            rejected.append(Rejected(f"invalid JSON: {exc.msg}", line_number))
            continue
        if isinstance(document, list):
            document = {"messages": document}
        outcome = _parse_object(document, f"{source_ref}#{line_number}")
        if isinstance(outcome, str):
            rejected.append(Rejected(outcome, line_number))
            continue
        pending.append(outcome)

    result = build_result(pending, source_ref=source_ref, limits=limits)
    return ImportResult(conversations=result.conversations, rejected=tuple(rejected) + result.rejected)


def _check_size(text: str, limits: Limits) -> None:
    if len(text.encode("utf-8")) > limits.max_file_bytes:
        raise IngestError(f"file exceeds the {limits.max_file_bytes // (1024 * 1024)} MB limit")


def _conversation_objects(document: Any) -> list[Any]:
    if isinstance(document, dict):
        if isinstance(document.get("conversations"), list):
            return list(document["conversations"])
        if "messages" in document or "turns" in document:
            return [document]
        raise IngestError("JSON object must contain 'conversations' or 'messages'")
    if isinstance(document, list):
        if not document:
            raise IngestError("JSON array is empty")
        if all(isinstance(item, dict) and "role" in item for item in document):
            return [{"messages": document}]
        return list(document)
    raise IngestError("JSON root must be an object or an array")


def _parse_object(
    obj: Any,
    fallback_id: str,
    source_line: int | None = None,
) -> PendingConversation | str:
    """Return a parsed conversation, or a rejection reason as a string."""
    if not isinstance(obj, dict):
        return "conversation must be a JSON object"
    messages = obj.get("messages", obj.get("turns"))
    if not isinstance(messages, list) or not messages:
        return "conversation has no messages"

    turns: list[ParsedTurn] = []
    for position, message in enumerate(messages, start=1):
        if not isinstance(message, dict):
            return f"message {position} is not an object"
        role_label = str(message.get("role", ""))
        resolved = resolve_role(role_label)
        if resolved is None:
            return f"message {position}: unknown role {role_label!r}"
        role, tool_name = resolved
        text = _message_text(message)
        if text is None or not text.strip():
            return f"message {position}: empty content"
        if role is Role.TOOL:
            tool_name = str(message.get("name") or tool_name or "tool")

        latency = _optional_int(message.get("latency_ms"), f"message {position} latency_ms")
        if isinstance(latency, str):
            return latency
        tokens = _optional_int(message.get("tokens"), f"message {position} tokens")
        if isinstance(tokens, str):
            return tokens

        turns.append(
            ParsedTurn(
                role=role,
                text=text,
                tool_name=tool_name,
                retrieved_context=_optional_str(message.get("retrieved_context")),
                tool_payload=_optional_str(message.get("tool_payload") or message.get("tool_output")),
                latency_ms=latency,
                tokens=tokens,
            )
        )

    source_raw = obj.get("source")
    if source_raw is None:
        source = SourceKind.UPLOAD
    elif not isinstance(source_raw, str):
        return f"source must be a string, got {source_raw!r}"
    else:
        try:
            source = SourceKind(source_raw)
        except ValueError:
            return f"unknown source {source_raw!r}"

    conversation_id = str(obj.get("conversation_id") or obj.get("id") or obj.get("session_id") or fallback_id)
    return PendingConversation(
        conversation_id=conversation_id,
        turns=turns,
        source_line=source_line,
        agent_id=_optional_str(obj.get("agent_id") or obj.get("agent")),
        agent_version=_optional_str(obj.get("agent_version") or obj.get("version")),
        intent=_optional_str(obj.get("intent") or obj.get("topic")),
        source=source,
        platform_run_id=_optional_str(obj.get("platform_run_id") or obj.get("run_id")),
        platform_trace_id=_optional_str(obj.get("platform_trace_id") or obj.get("trace_id")),
        feedback=_optional_str(obj.get("feedback")),
        reference_answer=_optional_str(obj.get("reference_answer") or obj.get("reference")),
        started_at=_optional_str(obj.get("started_at")),
    )


def _message_text(message: dict[str, Any]) -> str | None:
    content = message.get("content", message.get("text", message.get("message")))
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("type", "text") == "text"
        ]
        return "".join(parts)
    return None


def _optional_str(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def _optional_int(value: Any, where: str) -> int | str | None:
    """Parse one optional numeric field.

    Absent (`None`) stays `None`. A present value that is not a whole number returns a
    rejection reason, because silently dropping it would drop the capability it carries.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return f"{where} {value!r} is not a whole number"
    return value
