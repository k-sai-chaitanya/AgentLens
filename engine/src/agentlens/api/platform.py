"""Read-only Platform adapter seam.

The vendor Platform's P3 log export is not available in this environment. This module is the one
place that knows where Platform agents and recorded conversations come from: it reads the checked-in
registry and replay fixture. Nothing here writes to the Platform or opens a network connection.

Replace the two readers with the vendor adapter once the data contract is signed off; the API and
console consume the shape this module returns, not the fixture files behind it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentlens.domain.conversation import Conversation
from agentlens.ingest import IngestError, Limits, parse_json

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "tests" / "fixtures"
REGISTRY = FIXTURES / "agents.json"
LOGS = FIXTURES / "platform_conversations.json"


@dataclass(frozen=True, slots=True)
class PlatformAgent:
    """One row of the Platform registry, plus what this environment can replay for it."""

    id: str
    name: str
    kind: str
    environment: str
    version: str
    owner: str
    eligible: bool
    status: str
    reason: str | None
    conversations: int
    captured_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.kind,
            "environment": self.environment,
            "version": self.version,
            "owner": self.owner,
            "eligible": self.eligible,
            "status": self.status,
            "reason": self.reason,
            "conversations": self.conversations,
            "captured_at": self.captured_at,
        }


def _read(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise IngestError(f"platform {what} unavailable: {exc}") from exc


def _registry() -> list[dict[str, Any]]:
    document = _read(REGISTRY, "registry")
    if not isinstance(document, list):
        raise IngestError("platform registry must be a list")
    return [item for item in document if isinstance(item, dict)]


def _recorded() -> dict[str, Any]:
    document = _read(LOGS, "recorded conversations")
    if not isinstance(document, dict):
        raise IngestError("platform recorded conversations must be a mapping")
    return document


def list_agents() -> list[dict[str, Any]]:
    """Return every registry agent with its replay availability.

    `status` is `ready`, `blocked` (owner/eligibility) or `empty` (no recorded conversations).
    Only `ready` agents can be selected for a run.
    """
    recorded = _recorded()
    agents: list[dict[str, Any]] = []
    for entry in _registry():
        agent_id = str(entry.get("id") or "").strip()
        if not agent_id:
            continue
        log = recorded.get(agent_id)
        messages = log.get("conversations") if isinstance(log, dict) else None
        count = len(messages) if isinstance(messages, list) else 0
        eligible = bool(entry.get("elig"))
        skip = str(entry.get("skip") or "").strip()
        if not eligible:
            status, reason = "blocked", skip or "Owner has not opted in to testing"
        elif count == 0:
            status, reason = "empty", "No recorded conversations in the adapter test double"
        else:
            status, reason = "ready", None
        agents.append(
            PlatformAgent(
                id=agent_id,
                name=str(entry.get("name") or agent_id),
                kind=str(entry.get("type") or "Agent"),
                environment=str(entry.get("env") or "—"),
                version=str(entry.get("ver") or "—"),
                owner=str(entry.get("owner") or "—"),
                eligible=eligible,
                status=status,
                reason=reason,
                conversations=count,
                captured_at=(
                    str(log.get("captured_at"))
                    if isinstance(log, dict) and log.get("captured_at")
                    else None
                ),
            ).to_dict()
        )
    return agents


def get_agent(agent_id: str | None) -> dict[str, Any]:
    """Resolve one registry agent or raise a user-facing IngestError."""
    if not agent_id:
        raise IngestError("choose a platform agent before running an evaluation")
    for agent in list_agents():
        if agent["id"] == agent_id:
            return agent
    raise IngestError(f"unknown platform agent {agent_id!r}")


def conversations(agent_id: str, limit: int) -> list[Conversation]:
    """Load up to `limit` recorded conversations for one ready agent."""
    agent = get_agent(agent_id)
    if agent["status"] == "blocked":
        raise IngestError(f"{agent['name']} is not test-eligible: {agent['reason']}")
    if agent["status"] == "empty":
        raise IngestError(f"{agent['name']} has no recorded conversations in the adapter test double")

    log = _recorded().get(agent_id)
    payload = {"conversations": log.get("conversations") if isinstance(log, dict) else []}
    imported = parse_json(
        json.dumps(payload),
        source_ref=f"platform:{agent_id}",
        limits=Limits(),
    )
    if imported.blocked:
        raise IngestError("platform import blocked: more than 20% of records are invalid")
    if not imported.conversations:
        raise IngestError(f"no valid conversations recorded for {agent['name']}")
    return list(imported.conversations[:limit])
