"""The `/v1` surface.

Slice 1 of Phase 8 is the database-backed health check: the one endpoint that proves a
deployment's DSN, driver and reachable server are usable. Runs still live in the prototype store
until the persistence slice lands, and nothing here is authenticated yet.

`/v1/health` always answers 200 and states the database verdict in the body. It is a report, not a
readiness gate: a gate belongs with authentication, so that a failure cannot be mistaken for an
outage on a machine that simply has no database configured.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from agentlens import __version__
from agentlens.domain.config import ConfigurationError
from agentlens.store.session import probe
from agentlens.store.settings import DatabaseSettings

router = APIRouter(prefix="/v1")


@router.get("/health")
def health() -> dict[str, Any]:
    try:
        settings = DatabaseSettings.from_env()
    except ConfigurationError as exc:
        database: dict[str, Any] = {
            "configured": False,
            "reachable": False,
            "target": None,
            "server_version": None,
            "error": str(exc),
        }
    else:
        database = probe(settings)
    return {
        "status": "ok" if database["reachable"] else "degraded",
        "version": __version__,
        "database": database,
    }


__all__ = ["router"]
