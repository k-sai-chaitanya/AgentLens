"""Shared plumbing for the PostgreSQL integration tests.

They skip unless `AGENTLENS_TEST_DATABASE_URL` points at a throwaway database; see
`scripts/env.example.ps1`. Nothing here is imported by the package itself.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from sqlalchemy.orm import Session

from agentlens.store import DatabaseSettings, engine_for, session_factory, session_scope

ENGINE_ROOT = Path(__file__).resolve().parents[2]
TEST_URL = (os.environ.get("AGENTLENS_TEST_DATABASE_URL") or "").strip()
SKIP_REASON = "set AGENTLENS_TEST_DATABASE_URL to run the PostgreSQL tests"


def alembic_config() -> Config:
    config = Config(str(ENGINE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ENGINE_ROOT / "alembic"))
    return config


@contextmanager
def session_for(database: DatabaseSettings) -> Iterator[Session]:
    """A committed session on its own engine, disposed afterwards."""
    engine = engine_for(database)
    try:
        with session_scope(session_factory(engine)) as session:
            yield session
    finally:
        engine.dispose()
