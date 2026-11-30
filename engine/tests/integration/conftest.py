"""One migrated PostgreSQL database per test module, left migrated when the module ends."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command

from agentlens.store import DatabaseSettings
from agentlens.store.settings import ENV_DATABASE_URL
from tests.integration.support import SKIP_REASON, TEST_URL, alembic_config


@pytest.fixture(scope="module")
def database() -> Iterator[DatabaseSettings]:
    if not TEST_URL:
        pytest.skip(SKIP_REASON)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv(ENV_DATABASE_URL, TEST_URL)
    settings = DatabaseSettings.from_env()
    config = alembic_config()
    command.upgrade(config, "head")
    try:
        yield settings
    finally:
        # Drop and re-create: proves the migration reverses and leaves the database as it was found.
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        monkeypatch.undo()
