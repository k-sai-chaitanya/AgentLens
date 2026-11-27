"""Speaker labels shared by every text format."""

from __future__ import annotations

import re

from agentlens.domain.conversation import Role

_ROLE_WORDS: dict[str, Role] = {
    "user": Role.USER,
    "customer": Role.USER,
    "human": Role.USER,
    "client": Role.USER,
    "assistant": Role.ASSISTANT,
    "agent": Role.ASSISTANT,
    "bot": Role.ASSISTANT,
    "ai": Role.ASSISTANT,
    "system": Role.SYSTEM,
}

_TOOL = re.compile(r"^tool(?:\[([^\]]+)\])?$", re.IGNORECASE)


def resolve_role(speaker: str) -> tuple[Role, str | None] | None:
    """Map a speaker label to a role, or return None when the label is unknown.

    `Tool[name]` is recognised as a tool turn; a bare `Tool` uses the name `tool`.
    """
    label = speaker.strip()
    tool_match = _TOOL.match(label)
    if tool_match:
        return Role.TOOL, tool_match.group(1) or "tool"
    role = _ROLE_WORDS.get(label.lower())
    return (role, None) if role is not None else None
