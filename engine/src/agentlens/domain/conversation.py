"""Canonical conversation: the one shape every source is converted into.

Downstream code (routing, judges, scoring) sees only these objects. Invariants are enforced at
construction so a malformed conversation cannot travel further into the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Role(StrEnum):
    """Speaker roles. `TOOL` carries the tool name, everything else is conversational."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class Turn:
    """One message. `index` is 1-based and contiguous within its conversation."""

    index: int
    role: Role
    text: str
    tool_name: str | None = None

    def __post_init__(self) -> None:
        if self.index < 1:
            raise ValueError(f"turn index must be >= 1, got {self.index}")
        if not self.text.strip():
            raise ValueError(f"turn {self.index} has no text")
        if self.role is Role.TOOL and not self.tool_name:
            raise ValueError(f"turn {self.index} is a tool turn without a tool name")


@dataclass(frozen=True, slots=True)
class Conversation:
    """A validated conversation. Construct through `agentlens.ingest.normalize.make_conversation`."""

    conversation_id: str
    turns: tuple[Turn, ...]
    source_ref: str = "unknown"
    agent_id: str | None = None
    agent_version: str | None = None
    intent: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.conversation_id.strip():
            raise ValueError("conversation_id is required")
        if not self.turns:
            raise ValueError(f"conversation {self.conversation_id!r} has no turns")
        expected = tuple(range(1, len(self.turns) + 1))
        actual = tuple(turn.index for turn in self.turns)
        if actual != expected:
            raise ValueError(
                f"conversation {self.conversation_id!r} has non-contiguous turn indexes: {actual}"
            )

    @property
    def has_user_and_assistant(self) -> bool:
        roles = {turn.role for turn in self.turns}
        return Role.USER in roles and Role.ASSISTANT in roles

    @property
    def user_turns(self) -> tuple[Turn, ...]:
        return tuple(turn for turn in self.turns if turn.role is Role.USER)

    @property
    def character_count(self) -> int:
        return sum(len(turn.text) for turn in self.turns)
