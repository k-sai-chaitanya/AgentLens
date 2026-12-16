"""Declarative source profiles: the shape of a file, not its format.

A profile is data. It names where each canonical field lives (a column, a JSON path or a regex
group), how values map (role labels, numbers, timestamps) and how records are grouped and ordered.
No profile can execute code; the transform set is closed in `transforms.py`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agentlens.domain.config import ConfigurationError, load_document
from agentlens.ingest.mapping.transforms import TRANSFORMS
from agentlens.ingest.roles import resolve_role

MODES = ("table", "cell", "json", "lines", "segments")


@dataclass(frozen=True, slots=True)
class Field:
    """Where one canonical value comes from. `paths` is tried in order, which covers aliases."""

    column: str | int | None = None
    path: str | None = None
    paths: tuple[str, ...] = ()
    template: str | None = None
    transform: str | None = None
    format: str | None = None
    default: str | None = None
    map: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_value(cls, raw: Any, *, kind: str) -> Field:
        """Build a field from a bare string/number or a mapping.

        A bare value means a column name in table mode and a JSON path in json mode; `lines` mode
        reads the regex groups, so it has no bare fields.
        """
        if raw is None:
            return cls()
        if isinstance(raw, bool):
            raise ConfigurationError("a field cannot be a boolean")
        if isinstance(raw, int):
            if kind != "table":
                raise ConfigurationError("numeric fields are only valid in table mode")
            return cls(column=raw)
        if isinstance(raw, str):
            if kind == "table":
                return cls(column=raw)
            if kind == "json":
                return cls(path=raw)
            return cls()
        if not isinstance(raw, dict):
            raise ConfigurationError(f"a field must be a string, number or mapping, got {raw!r}")

        allowed = {"column", "path", "paths", "template", "transform", "format", "default", "map"}
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise ConfigurationError(f"unknown field key(s): {', '.join(unknown)}")
        paths = raw.get("paths") or ()
        if not isinstance(paths, (list, tuple)):
            raise ConfigurationError("'paths' must be a list")
        mapping = raw.get("map") or {}
        if not isinstance(mapping, dict):
            raise ConfigurationError("'map' must be a mapping")
        return cls(
            column=raw.get("column"),
            path=raw.get("path"),
            paths=tuple(str(item) for item in paths),
            template=_optional_str(raw.get("template")),
            transform=_optional_str(raw.get("transform")),
            format=_optional_str(raw.get("format")),
            default=_optional_str(raw.get("default")),
            map={str(key): str(value) for key, value in mapping.items()},
        )


@dataclass(frozen=True, slots=True)
class SourceProfile:
    """A versioned mapping from one document layout to the canonical conversation."""

    id: str
    version: int
    mode: str
    description: str = ""
    header: bool = True
    #: Workbook sheet name or 1-based table index. None means the first table.
    table: str | int | None = None
    group_by: str | int | None = None
    order_by: str | int | None = None
    record_path: str | None = None
    message_paths: tuple[str, ...] = ("messages", "turns")
    speaker_pattern: str | None = None
    separator: str | None = None
    fields: Mapping[str, Field] = field(default_factory=dict)
    conversation: Mapping[str, Field] = field(default_factory=dict)
    role_map: Mapping[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    evidence: tuple[str, ...] = ()

    def require(self, name: str) -> Field:
        try:
            return self.fields[name]
        except KeyError as exc:
            raise ConfigurationError(f"profile {self.id!r} has no field {name!r}") from exc

    def role_for(self, label: str) -> str:
        """Apply the profile's label map, then the shared role vocabulary."""
        mapped = self.role_map.get(label, label)
        return mapped

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ConfigurationError(f"{self.id}: mode must be one of {', '.join(MODES)}")
        if not self.id.strip():
            raise ConfigurationError("a profile needs an id")
        if self.version < 1:
            raise ConfigurationError(f"{self.id}: version must be >= 1")

        for _name, spec in (*self.fields.items(), *self.conversation.items()):
            if spec.transform is not None and spec.transform not in TRANSFORMS:
                raise ConfigurationError(
                    f"{self.id}: unknown transform {spec.transform!r}; "
                    f"choose from {', '.join(sorted(TRANSFORMS))}"
                )

        if self.mode == "table":
            for name in ("conversation_id", "role", "text"):
                self.require(name)
        elif self.mode == "json":
            if not self.record_path:
                raise ConfigurationError(f"{self.id}: json mode needs 'record_path'")
            for name in ("role", "text"):
                self.require(name)
        elif self.mode == "segments":
            # Every segment must carry a speaker; the mapper rejects one that does not. There is no
            # speaker_pattern here because the provider already split the transcript into segments.
            pass
        elif self.mode in {"lines", "cell"}:
            if self.mode == "cell":
                self.require("conversation_id")
                self.require("transcript")
            if not self.speaker_pattern:
                raise ConfigurationError(f"{self.id}: {self.mode} mode needs 'speaker_pattern'")
            try:
                pattern = re.compile(self.speaker_pattern)
            except re.error as exc:
                raise ConfigurationError(f"{self.id}: invalid speaker_pattern: {exc}") from exc
            missing = {"speaker", "text"} - set(pattern.groupindex)
            if missing:
                raise ConfigurationError(
                    f"{self.id}: speaker_pattern needs named groups {sorted(missing)}"
                )
            if self.separator is not None:
                try:
                    re.compile(self.separator)
                except re.error as exc:
                    raise ConfigurationError(f"{self.id}: invalid separator: {exc}") from exc

        for label, role in self.role_map.items():
            if resolve_role(role) is None:
                raise ConfigurationError(
                    f"{self.id}: role_map[{label!r}] = {role!r} is not a known role"
                )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "mode": self.mode,
            "description": self.description,
            "header": self.header,
            "table": self.table,
            "group_by": self.group_by,
            "order_by": self.order_by,
            "record_path": self.record_path,
            "message_paths": list(self.message_paths),
            "speaker_pattern": self.speaker_pattern,
            "separator": self.separator,
            "fields": {
                name: _field_to_dict(spec)
                for name, spec in sorted(self.fields.items())
            },
            "conversation": {
                name: _field_to_dict(spec)
                for name, spec in sorted(self.conversation.items())
            },
            "role_map": dict(sorted(self.role_map.items())),
            "confidence": self.confidence,
            "evidence": list(self.evidence),
        }


def _optional_str(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _table_value(value: Any) -> str | int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ConfigurationError("'table' must be a sheet name or a 1-based index")
    return value


def _field_to_dict(spec: Field) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if spec.column is not None:
        result["column"] = spec.column
    if spec.path is not None:
        result["path"] = spec.path
    if spec.paths:
        result["paths"] = list(spec.paths)
    if spec.template is not None:
        result["template"] = spec.template
    if spec.transform is not None:
        result["transform"] = spec.transform
    if spec.format is not None:
        result["format"] = spec.format
    if spec.default is not None:
        result["default"] = spec.default
    if spec.map:
        result["map"] = dict(spec.map)
    return result


def profile_from_dict(document: Mapping[str, Any]) -> SourceProfile:
    """Validate a profile document. Unknown keys are refused so a typo cannot be ignored."""
    allowed = {
        "id",
        "version",
        "mode",
        "description",
        "header",
        "table",
        "group_by",
        "order_by",
        "record_path",
        "message_paths",
        "speaker_pattern",
        "separator",
        "fields",
        "conversation",
        "role_map",
        "confidence",
        "evidence",
    }
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise ConfigurationError(f"unknown profile key(s): {', '.join(unknown)}")

    mode = str(document.get("mode") or "").strip()
    raw_fields = document.get("fields") or {}
    raw_conversation = document.get("conversation") or {}
    if not isinstance(raw_fields, dict) or not isinstance(raw_conversation, dict):
        raise ConfigurationError("'fields' and 'conversation' must be mappings")
    role_map = document.get("role_map") or {}
    if not isinstance(role_map, dict):
        raise ConfigurationError("'role_map' must be a mapping")
    message_paths = document.get("message_paths") or ("messages", "turns")
    if not isinstance(message_paths, (list, tuple)):
        raise ConfigurationError("'message_paths' must be a list")

    profile = SourceProfile(
        id=str(document.get("id") or "").strip(),
        version=int(document.get("version", 1)),
        mode=mode,
        description=str(document.get("description") or ""),
        header=bool(document.get("header", True)),
        table=_table_value(document.get("table")),
        group_by=document.get("group_by"),
        order_by=document.get("order_by"),
        record_path=_optional_str(document.get("record_path")),
        message_paths=tuple(str(item) for item in message_paths),
        speaker_pattern=_optional_str(document.get("speaker_pattern")),
        separator=_optional_str(document.get("separator")),
        fields={
            str(name): Field.from_value(value, kind=mode)
            for name, value in raw_fields.items()
        },
        conversation={
            str(name): Field.from_value(value, kind=mode)
            for name, value in raw_conversation.items()
        },
        role_map={str(key): str(value) for key, value in role_map.items()},
        confidence=float(document.get("confidence", 0.0)),
        evidence=tuple(str(item) for item in document.get("evidence") or ()),
    )
    profile.validate()
    return profile


def load_profile(value: str | Path | Mapping[str, Any]) -> SourceProfile:
    """Load a built-in id, a YAML/JSON path, or an already-parsed mapping."""
    if isinstance(value, Mapping):
        return profile_from_dict(value)
    if isinstance(value, Path):
        return profile_from_dict(load_document(value))
    text = str(value)
    builtin = builtin_profiles().get(text)
    if builtin is not None:
        return builtin
    path = Path(text)
    if path.suffix.lower() in {".yaml", ".yml", ".json"}:
        if not path.is_file():
            raise ConfigurationError(f"profile file not found: {path}")
        return profile_from_dict(load_document(path))
    raise ConfigurationError(
        f"unknown profile {text!r}; use a built-in ({', '.join(sorted(builtin_profiles()))}) "
        "or a .yaml/.json path"
    )


def builtin_profiles() -> Mapping[str, SourceProfile]:
    """The profiles that ship with the engine, keyed by id."""
    return _BUILTINS


_OPTIONAL_TURNS: Mapping[str, Field] = MappingProxyType(
    {
        "timestamp": Field(paths=("timestamp", "time", "sent_at", "created_at")),
        "retrieved_context": Field(paths=("retrieved_context", "context", "retrieval_context")),
        "tool_payload": Field(paths=("tool_payload", "tool_output", "payload")),
        "latency_ms": Field(paths=("latency_ms", "latency", "response_time_ms"), transform="to_int"),
        "tokens": Field(paths=("tokens", "token_count", "tokens_used"), transform="to_int"),
    }
)

_OPTIONAL_CONVERSATION: Mapping[str, Field] = MappingProxyType(
    {
        "agent_id": Field(paths=("agent_id", "agent")),
        "agent_version": Field(paths=("agent_version", "version", "ver")),
        "intent": Field(paths=("intent", "topic")),
        "feedback": Field(paths=("feedback", "user_feedback", "rating")),
        "reference_answer": Field(paths=("reference_answer", "reference", "expected_answer")),
        "started_at": Field(paths=("started_at", "start_time", "conversation_start")),
    }
)

_BUILTINS: Mapping[str, SourceProfile] = MappingProxyType(
    {
        "canonical-csv": profile_from_dict(
            {
                "id": "canonical-csv",
                "version": 1,
                "mode": "table",
                "description": "One message per row; conversation_id, role and message columns.",
                "fields": {
                    "conversation_id": {
                        "paths": [
                            "conversation_id",
                            "conv_id",
                            "session",
                            "session_id",
                            "chat_id",
                            "id",
                        ]
                    },
                    "role": {"paths": ["role", "speaker", "sender", "author", "from"]},
                    "text": {"paths": ["message", "content", "text", "body", "utterance"]},
                    **{
                        name: {"paths": list(spec.paths)}
                        for name, spec in _OPTIONAL_TURNS.items()
                    },
                },
                "conversation": {
                    name: {"paths": list(spec.paths)}
                    for name, spec in _OPTIONAL_CONVERSATION.items()
                },
                "role_map": {
                    "customer": "user",
                    "human": "user",
                    "client": "user",
                    "agent": "assistant",
                    "bot": "assistant",
                    "ai": "assistant",
                },
            }
        ),
        "canonical-json": profile_from_dict(
            {
                "id": "canonical-json",
                "version": 1,
                "mode": "json",
                "description": "Conversations under a top-level list; one message object per turn.",
                "record_path": "conversations|$[*]|$",
                "message_paths": ["messages", "turns"],
                "fields": {
                    "conversation_id": {"paths": ["conversation_id", "id", "session_id"]},
                    "role": {"paths": ["role", "speaker", "from"]},
                    "text": {"paths": ["content", "text", "message", "body"]},
                    "timestamp": {"paths": ["timestamp", "time", "sent_at"]},
                    "retrieved_context": {"paths": ["retrieved_context", "context"]},
                    "tool_payload": {"paths": ["tool_payload", "tool_output"]},
                    "latency_ms": {"paths": ["latency_ms", "latency"], "transform": "to_int"},
                    "tokens": {"paths": ["tokens", "token_count"], "transform": "to_int"},
                },
                "conversation": {
                    "agent_id": {"paths": ["agent_id", "agent"]},
                    "agent_version": {"paths": ["agent_version", "version"]},
                    "intent": {"paths": ["intent", "topic"]},
                    "feedback": {"paths": ["feedback"]},
                    "reference_answer": {"paths": ["reference_answer", "reference"]},
                    "started_at": {"paths": ["started_at"]},
                },
                "role_map": {
                    "customer": "user",
                    "human": "user",
                    "client": "user",
                    "agent": "assistant",
                    "bot": "assistant",
                    "ai": "assistant",
                },
            }
        ),
        "audio-segments": profile_from_dict(
            {
                "id": "audio-segments",
                "version": 1,
                "mode": "segments",
                "description": "Diarized audio transcript: one provider segment per turn.",
                "role_map": {
                    "customer": "user",
                    "caller": "user",
                    "human": "user",
                    "client": "user",
                    "agent": "assistant",
                    "bot": "assistant",
                    "assistant": "assistant",
                    "system": "system",
                },
            }
        ),
        "speaker-text": profile_from_dict(
            {
                "id": "speaker-text",
                "version": 1,
                "mode": "lines",
                "description": "Speaker-prefixed lines, conversations separated by three or more dashes.",
                "speaker_pattern": r"^\s*(?P<speaker>[A-Za-z]+(?:\[[^\]]+\])?)\s*:\s*(?P<text>.*)$",
                "separator": r"^\s*-{3,}\s*$",
                "role_map": {
                    "customer": "user",
                    "human": "user",
                    "client": "user",
                    "agent": "assistant",
                    "bot": "assistant",
                    "ai": "assistant",
                },
            }
        ),
    }
)


__all__ = [
    "MODES",
    "Field",
    "SourceProfile",
    "builtin_profiles",
    "load_profile",
    "profile_from_dict",
]
