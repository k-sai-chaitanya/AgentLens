"""Apply a SourceProfile to a RawDocument.

The mapper is deterministic: the same document and profile produce the same conversations. It never
calls a model, never invents a role or a timestamp, and leaves validation to `build_result` so every
format shares one gate.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, cast

from agentlens.domain.conversation import Role, SourceKind
from agentlens.ingest.build import PendingConversation, build_result
from agentlens.ingest.decode.raw import RawDocument
from agentlens.ingest.mapping.paths import PathError, select, select_list
from agentlens.ingest.mapping.profile import Field, SourceProfile
from agentlens.ingest.mapping.transforms import apply_transform, parse_timestamp
from agentlens.ingest.normalize import ParsedTurn
from agentlens.ingest.report import ImportResult, IngestError, Limits, Rejected
from agentlens.ingest.roles import resolve_role

_CONVERSATION_KEYS = (
    "agent_id",
    "agent_version",
    "intent",
    "feedback",
    "reference_answer",
    "started_at",
)


def _norm(value: str) -> str:
    return value.strip().lstrip("\ufeff").lower().replace(" ", "_").replace("-", "_")


def _header_positions(headers: Sequence[str]) -> dict[str, int]:
    return {_norm(header): index for index, header in enumerate(headers)}


def _spec_names(spec: Field) -> list[str]:
    names: list[str] = []
    if isinstance(spec.column, str):
        names.append(spec.column)
    names.extend(spec.paths)
    return names


def _column_index(positions: Mapping[str, int], spec: Field) -> int | None:
    if isinstance(spec.column, int):
        return spec.column - 1
    for name in _spec_names(spec):
        index = positions.get(_norm(name))
        if index is not None:
            return index
    return None


def _row_value(
    row: Sequence[str],
    positions: Mapping[str, int],
    spec: Field,
    *,
    name: str,
    required: bool,
) -> object | None:
    index = _column_index(positions, spec)
    if index is None:
        if spec.default is not None:
            return spec.default
        if required:
            wanted = spec.column if isinstance(spec.column, str) else ", ".join(spec.paths)
            headers = ", ".join(sorted(positions)) or "(none)"
            raise IngestError(
                f"column {wanted!r} for {name} was not found; headers are: {headers}"
            )
        return None
    raw = row[index].strip() if index < len(row) else ""
    if not raw:
        if spec.default is not None:
            return spec.default
        if required:
            raise ValueError(f"{name} is empty")
        return None
    return _transform_value(raw, spec, name=name)


def _transform_value(raw: str, spec: Field, *, name: str) -> object:
    if spec.transform is not None:
        try:
            return apply_transform(
                spec.transform, raw, fmt=spec.format, mapping=spec.map
            )
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
    if spec.map:
        return apply_transform("map_value", raw, mapping=spec.map)
    if name == "timestamp":
        try:
            return parse_timestamp(raw)
        except ValueError as exc:
            raise ValueError(f"timestamp: {exc}") from exc
    return raw


def _conversation_values(
    row: Sequence[str],
    positions: Mapping[str, int],
    profile: SourceProfile,
) -> dict[str, object]:
    values: dict[str, object] = {}
    for name in _CONVERSATION_KEYS:
        spec = profile.conversation.get(name)
        if spec is None:
            continue
        value = _row_value(row, positions, spec, name=name, required=False)
        if value is not None:
            values[name] = value
    return values


def _turn_from_row(
    row: Sequence[str],
    positions: Mapping[str, int],
    profile: SourceProfile,
) -> ParsedTurn:
    role_spec = profile.require("role")
    raw_role = _row_value(row, positions, role_spec, name="role", required=True)
    mapped = _transform_value(str(raw_role), role_spec, name="role")
    role_label = str(mapped)
    role_label = profile.role_map.get(role_label, role_label)
    resolved = resolve_role(role_label)
    if resolved is None:
        raise ValueError(f"unknown role {raw_role!r}")
    role, tool_name = resolved

    text = _row_value(row, positions, profile.require("text"), name="text", required=True)
    turn = ParsedTurn(role=role, text=str(text), tool_name=tool_name)

    if "timestamp" in profile.fields:
        spec = profile.fields["timestamp"]
        value = _row_value(row, positions, spec, name="timestamp", required=False)
        if value is not None:
            turn = _replace(turn, timestamp=str(value))
    if "retrieved_context" in profile.fields:
        spec = profile.fields["retrieved_context"]
        value = _row_value(row, positions, spec, name="retrieved_context", required=False)
        if value is not None:
            turn = _replace(turn, retrieved_context=str(value))
    if "tool_payload" in profile.fields:
        spec = profile.fields["tool_payload"]
        value = _row_value(row, positions, spec, name="tool_payload", required=False)
        if value is not None:
            turn = _replace(turn, tool_payload=str(value))
    if "latency_ms" in profile.fields:
        spec = profile.fields["latency_ms"]
        value = _row_value(row, positions, spec, name="latency_ms", required=False)
        if value is not None:
            turn = _replace(turn, latency_ms=_as_int(value))
    if "tokens" in profile.fields:
        spec = profile.fields["tokens"]
        value = _row_value(row, positions, spec, name="tokens", required=False)
        if value is not None:
            turn = _replace(turn, tokens=_as_int(value))
    return turn


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("a boolean is not a whole number")
    if isinstance(value, int):
        return value
    return int(str(value))


def _replace(turn: ParsedTurn, **changes: object) -> ParsedTurn:
    """Small local replacement so ParsedTurn stays frozen."""
    return replace(turn, **cast(Any, changes))


def _metadata(profile: SourceProfile, document: RawDocument) -> dict[str, str]:
    return {
        "_mapping_profile": profile.id,
        "_mapping_version": str(profile.version),
        "_source_format": document.format,
    }


def _select_table(document: RawDocument, profile: SourceProfile):
    if not document.tables:
        raise IngestError(f"profile {profile.id} expects a table, but {document.name} has none")
    if profile.table is None:
        return document.tables[0]
    if isinstance(profile.table, int):
        index = profile.table - 1
        if 0 <= index < len(document.tables):
            return document.tables[index]
        raise IngestError(
            f"profile {profile.id}: table index {profile.table} is out of range; "
            f"{len(document.tables)} table(s) are available"
        )
    wanted = profile.table.strip().casefold()
    for table in document.tables:
        if (table.name or "").strip().casefold() == wanted:
            return table
    names = ", ".join(repr(table.name) for table in document.tables)
    raise IngestError(f"profile {profile.id}: sheet {profile.table!r} not found; sheets are: {names}")


def _apply_table(
    document: RawDocument,
    profile: SourceProfile,
    limits: Limits,
) -> ImportResult:
    table = _select_table(document, profile)
    if not table.rows:
        raise IngestError(f"{document.name} has an empty table")
    positions = _header_positions(table.headers)
    body: Sequence[tuple[str, ...]] = table.body

    if profile.order_by is not None:
        order_spec = Field.from_value(profile.order_by, kind="table")
        index = _column_index(positions, order_spec)
        if index is None:
            raise IngestError(f"profile {profile.id}: order_by column was not found")
        body = tuple(sorted(body, key=lambda row: _sort_key(row[index] if index < len(row) else "")))

    group_spec: Field | None
    if profile.group_by is not None:
        group_spec = Field.from_value(profile.group_by, kind="table")
    else:
        candidate = profile.fields.get("conversation_id")
        group_spec = (
            candidate
            if candidate is not None and _column_index(positions, candidate) is not None
            else None
        )

    groups: OrderedDict[str, list[tuple[int, tuple[str, ...]]]] = OrderedDict()
    rejected: list[Rejected] = []
    if group_spec is None:
        # A table with no conversation column is one conversation: grouping by speaker would make
        # two one-sided conversations and reject both.
        groups[f"{document.name}#1"] = [(2, row) for row in body]
    else:
        for row_number, row in enumerate(body, start=2):
            try:
                group = _row_value(row, positions, group_spec, name="conversation_id", required=True)
            except IngestError:
                raise
            except ValueError as exc:
                rejected.append(Rejected(str(exc), row_number))
                continue
            groups.setdefault(str(group), []).append((row_number, row))

    pending: list[PendingConversation] = []
    warnings: list[str] = list(document.warnings)
    for conversation_id, items in groups.items():
        first = items[0][1]
        try:
            values = _conversation_values(first, positions, profile)
        except IngestError:
            raise
        except ValueError as exc:
            rejected.append(Rejected(f"conversation {conversation_id!r}: {exc}", items[0][0]))
            continue

        turns: list[ParsedTurn] = []
        for row_number, row in items:
            try:
                turns.append(_turn_from_row(row, positions, profile))
            except IngestError:
                raise
            except ValueError as exc:
                rejected.append(Rejected(f"conversation {conversation_id!r}: {exc}", row_number))

        pending.append(
            PendingConversation(
                conversation_id=conversation_id,
                turns=turns,
                source_line=items[0][0],
                agent_id=_str_or_none(values.get("agent_id")),
                agent_version=_str_or_none(values.get("agent_version")),
                intent=_str_or_none(values.get("intent")),
                feedback=_str_or_none(values.get("feedback")),
                reference_answer=_str_or_none(values.get("reference_answer")),
                started_at=_str_or_none(values.get("started_at")),
                metadata=_metadata(profile, document),
                source=SourceKind.UPLOAD,
            )
        )

    result = build_result(pending, source_ref=document.name, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
        warnings=tuple(warnings),
        profile_id=profile.id,
        mapping_version=profile.version,
        source_format=document.format,
    )


_CLOCK = re.compile(r"^(\d{1,3}):(\d{2})(?::(\d{2}))?$")


def _sort_key(value: str) -> tuple[int, object]:
    text = value.strip()
    match = _CLOCK.match(text)
    if match is not None:
        first, second, third = (int(group) for group in match.groups(default="0"))
        seconds = first * 60 + second if match.group(3) is None else first * 3600 + second * 60 + third
        return (0, seconds)
    try:
        return (0, int(text))
    except ValueError:
        return (1, text.casefold())


def _str_or_none(value: object | None) -> str | None:
    return None if value is None else str(value)


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        parts = [
            str(part.get("text", ""))
            for part in value
            if isinstance(part, dict) and part.get("type", "text") == "text"
        ]
        return "".join(parts) if parts else None
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _path_value(
    record: Mapping[str, Any],
    spec: Field,
    *,
    name: str,
    required: bool,
) -> object | None:
    paths: list[str] = []
    if spec.path:
        paths.append(spec.path)
    paths.extend(spec.paths)
    for path in paths:
        value = select(record, path)
        text = _as_text(value)
        if text not in (None, ""):
            return _transform_value(text, spec, name=name)
    if spec.default is not None:
        return spec.default
    if required:
        wanted = spec.path or (spec.paths[0] if spec.paths else "?")
        raise ValueError(f"path {wanted!r} for {name} was not found or was empty")
    return None


def _apply_json(
    document: RawDocument,
    profile: SourceProfile,
    limits: Limits,
) -> ImportResult:
    if document.document is None:
        raise IngestError(f"profile {profile.id} expects JSON, but {document.name} has none")
    try:
        records = select_list(document.document, profile.record_path or "")
    except PathError as exc:
        raise IngestError(f"profile {profile.id}: {exc}") from exc
    if not records:
        raise IngestError(f"profile {profile.id}: record_path selected no records")

    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    warnings: list[str] = list(document.warnings)

    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            rejected.append(Rejected(f"record {index} is not an object"))
            continue

        messages: list[Any] | None = None
        for candidate in profile.message_paths:
            value = select(record, candidate)
            if isinstance(value, list):
                messages = value
                break
        if not messages:
            rejected.append(Rejected(f"record {index} has no message list"))
            continue

        try:
            values = {
                name: _path_value(record, profile.conversation[name], name=name, required=False)
                for name in _CONVERSATION_KEYS
                if name in profile.conversation
            }
        except ValueError as exc:
            rejected.append(Rejected(f"record {index}: {exc}"))
            continue

        conversation_spec = profile.fields.get("conversation_id")
        if conversation_spec is not None:
            try:
                conversation_id = _path_value(
                    record, conversation_spec, name="conversation_id", required=False
                )
            except ValueError as exc:
                rejected.append(Rejected(f"record {index}: {exc}"))
                continue
        else:
            conversation_id = None
        identifier = str(conversation_id) if conversation_id not in (None, "") else f"{document.name}#{index}"

        turns: list[ParsedTurn] = []
        for position, message in enumerate(messages, start=1):
            if not isinstance(message, dict):
                rejected.append(Rejected(f"record {index} message {position} is not an object"))
                continue
            try:
                raw_role = _path_value(
                    message, profile.require("role"), name="role", required=True
                )
                role_label = str(raw_role)
                role_label = profile.role_map.get(role_label, role_label)
                resolved = resolve_role(role_label)
                if resolved is None:
                    raise ValueError(f"unknown role {raw_role!r}")
                role, tool_name = resolved
                text = _path_value(message, profile.require("text"), name="text", required=True)
                turn = ParsedTurn(role=role, text=str(text), tool_name=tool_name)
                for name in ("timestamp", "retrieved_context", "tool_payload", "latency_ms", "tokens"):
                    if name not in profile.fields:
                        continue
                    value = _path_value(message, profile.fields[name], name=name, required=False)
                    if value is None:
                        continue
                    if name == "timestamp":
                        turn = _replace(turn, timestamp=str(value))
                    elif name == "retrieved_context":
                        turn = _replace(turn, retrieved_context=str(value))
                    elif name == "tool_payload":
                        turn = _replace(turn, tool_payload=str(value))
                    elif name == "latency_ms":
                        turn = _replace(turn, latency_ms=_as_int(value))
                    else:
                        turn = _replace(turn, tokens=_as_int(value))
                turns.append(turn)
            except (ValueError, TypeError) as exc:
                rejected.append(Rejected(f"record {index} message {position}: {exc}"))

        pending.append(
            PendingConversation(
                conversation_id=identifier,
                turns=turns,
                source_line=index,
                agent_id=_str_or_none(values.get("agent_id")),
                agent_version=_str_or_none(values.get("agent_version")),
                intent=_str_or_none(values.get("intent")),
                feedback=_str_or_none(values.get("feedback")),
                reference_answer=_str_or_none(values.get("reference_answer")),
                started_at=_str_or_none(values.get("started_at")),
                metadata=_metadata(profile, document),
                source=SourceKind.UPLOAD,
            )
        )

    result = build_result(pending, source_ref=document.name, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
        warnings=tuple(warnings),
        profile_id=profile.id,
        mapping_version=profile.version,
        source_format=document.format,
    )


def _apply_lines(
    document: RawDocument,
    profile: SourceProfile,
    limits: Limits,
) -> ImportResult:
    if not document.lines:
        raise IngestError(f"profile {profile.id} expects text lines, but {document.name} has none")
    pattern = re.compile(profile.speaker_pattern or "")
    separator = re.compile(profile.separator) if profile.separator else None

    chunks: list[tuple[int, list[str]]] = []
    current: list[str] = []
    start = 1
    for number, line in enumerate(document.lines, start=1):
        text = line.text
        if separator is not None and separator.match(text):
            if current:
                chunks.append((start, current))
                current = []
            continue
        if not current:
            start = number
        current.append(text)
    if current:
        chunks.append((start, current))

    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    warnings: list[str] = list(document.warnings)
    for ordinal, (start_line, lines) in enumerate(chunks, start=1):
        trimmed, skipped = _trim_preamble(lines, pattern, profile)
        if skipped:
            warnings.append(
                f"conversation {ordinal}: skipped {skipped} line(s) before the first speaker"
            )
        turns, error = _parse_lines_chunk(trimmed, pattern, profile, start_line + skipped)
        if error is not None:
            rejected.append(Rejected(f"conversation {ordinal}: {error}", start_line))
            continue
        if not turns:
            rejected.append(Rejected(f"conversation {ordinal}: no messages", start_line))
            continue

        identifier = _line_identifier(profile, document, ordinal)
        pending.append(
            PendingConversation(
                conversation_id=identifier,
                turns=turns,
                source_line=start_line,
                metadata=_metadata(profile, document),
                source=SourceKind.UPLOAD,
            )
        )

    result = build_result(pending, source_ref=document.name, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
        warnings=tuple(warnings),
        profile_id=profile.id,
        mapping_version=profile.version,
        source_format=document.format,
    )


def _trim_preamble(
    lines: Sequence[str],
    pattern: re.Pattern[str],
    profile: SourceProfile,
) -> tuple[list[str], int]:
    """Drop a title/heading before the first speaker; report how many lines were skipped."""
    for index, text in enumerate(lines):
        match = pattern.match(text)
        if match is None:
            continue
        label = match.group("speaker").strip()
        label = profile.role_map.get(label, label)
        if resolve_role(label) is not None:
            return list(lines[index:]), index
    return list(lines), 0


def _parse_lines_chunk(
    lines: Sequence[str],
    pattern: re.Pattern[str],
    profile: SourceProfile,
    start_line: int,
) -> tuple[list[ParsedTurn], str | None]:
    turns: list[ParsedTurn] = []
    role: Role | None = None
    tool: str | None = None
    messages: list[str] = []

    for offset, text in enumerate(lines):
        match = pattern.match(text)
        resolved = None
        if match is not None:
            label = match.group("speaker").strip()
            label = profile.role_map.get(label, label)
            resolved = resolve_role(label)
        if match is not None and resolved is not None:
            if role is not None:
                turns.append(
                    ParsedTurn(role=role, text="\n".join(messages).strip(), tool_name=tool)
                )
            role, tool = resolved
            messages = [match.group("text")]
            continue
        if role is None:
            return [], f"line {start_line + offset}: text before the first speaker"
        messages.append(text)

    if role is not None:
        turns.append(ParsedTurn(role=role, text="\n".join(messages).strip(), tool_name=tool))
    return turns, None


def _apply_cell(
    document: RawDocument,
    profile: SourceProfile,
    limits: Limits,
) -> ImportResult:
    table = _select_table(document, profile)
    if not table.rows:
        raise IngestError(f"{document.name} has an empty table")
    positions = _header_positions(table.headers)
    pattern = re.compile(profile.speaker_pattern or "")
    pending: list[PendingConversation] = []
    rejected: list[Rejected] = []
    warnings: list[str] = list(document.warnings)

    for row_number, row in enumerate(table.body, start=2):
        try:
            conversation_id = _row_value(
                row, positions, profile.require("conversation_id"), name="conversation_id", required=True
            )
            transcript = _row_value(
                row, positions, profile.require("transcript"), name="transcript", required=True
            )
        except IngestError:
            raise
        except ValueError as exc:
            rejected.append(Rejected(str(exc), row_number))
            continue

        lines = str(transcript).splitlines()
        trimmed, skipped = _trim_preamble(lines, pattern, profile)
        if skipped:
            warnings.append(
                f"row {row_number}: skipped {skipped} line(s) before the first speaker"
            )
        turns, error = _parse_lines_chunk(trimmed, pattern, profile, row_number + skipped)
        if error is not None:
            rejected.append(Rejected(f"conversation {conversation_id!r}: {error}", row_number))
            continue
        if not turns:
            rejected.append(Rejected(f"conversation {conversation_id!r}: no messages", row_number))
            continue

        try:
            values = _conversation_values(row, positions, profile)
        except IngestError:
            raise
        except ValueError as exc:
            rejected.append(Rejected(f"conversation {conversation_id!r}: {exc}", row_number))
            continue

        pending.append(
            PendingConversation(
                conversation_id=str(conversation_id),
                turns=turns,
                source_line=row_number,
                agent_id=_str_or_none(values.get("agent_id")),
                agent_version=_str_or_none(values.get("agent_version")),
                intent=_str_or_none(values.get("intent")),
                feedback=_str_or_none(values.get("feedback")),
                reference_answer=_str_or_none(values.get("reference_answer")),
                started_at=_str_or_none(values.get("started_at")),
                metadata=_metadata(profile, document),
                source=SourceKind.UPLOAD,
            )
        )

    result = build_result(pending, source_ref=document.name, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
        warnings=tuple(warnings),
        profile_id=profile.id,
        mapping_version=profile.version,
        source_format=document.format,
    )


def _apply_segments(
    document: RawDocument,
    profile: SourceProfile,
    limits: Limits,
) -> ImportResult:
    if not document.lines:
        raise IngestError(f"profile {profile.id} expects segments, but {document.name} has none")
    turns: list[ParsedTurn] = []
    rejected: list[Rejected] = []
    for line in document.lines:
        if not line.speaker:
            rejected.append(
                Rejected(
                    "segment has no speaker label; configure a diarized provider or a channel map"
                )
            )
            continue
        label = profile.role_map.get(line.speaker, line.speaker)
        resolved = resolve_role(label)
        if resolved is None:
            rejected.append(Rejected(f"unknown speaker {line.speaker!r}"))
            continue
        role, tool_name = resolved
        turns.append(
            ParsedTurn(
                role=role,
                text=line.text,
                tool_name=tool_name,
                start_ms=line.start_ms,
                end_ms=line.end_ms,
            )
        )
    if not turns:
        raise IngestError(
            f"{document.name}: no audio segment could be assigned a speaker role. A diarized "
            "transcript or a channel map is required before evaluation."
        )

    pending = [
        PendingConversation(
            conversation_id=f"{document.name}#1",
            turns=turns,
            metadata=_metadata(profile, document),
            source=SourceKind.UPLOAD,
        )
    ]
    result = build_result(pending, source_ref=document.name, limits=limits)
    return ImportResult(
        conversations=result.conversations,
        rejected=tuple(rejected) + result.rejected,
        warnings=document.warnings,
        profile_id=profile.id,
        mapping_version=profile.version,
        source_format=document.format,
    )


def _line_identifier(profile: SourceProfile, document: RawDocument, ordinal: int) -> str:
    spec = profile.fields.get("conversation_id")
    if spec is not None and spec.template:
        return spec.template.format(name=document.name, ordinal=ordinal)
    return f"{document.name}#{ordinal}"


def apply_profile(
    document: RawDocument,
    profile: SourceProfile,
    *,
    limits: Limits | None = None,
) -> ImportResult:
    """Map a RawDocument into canonical conversations using one profile."""
    profile.validate()
    limits = limits or Limits()
    if profile.mode == "table":
        return _apply_table(document, profile, limits)
    if profile.mode == "json":
        return _apply_json(document, profile, limits)
    if profile.mode == "cell":
        return _apply_cell(document, profile, limits)
    if profile.mode == "segments":
        return _apply_segments(document, profile, limits)
    return _apply_lines(document, profile, limits)


__all__ = ["apply_profile"]
