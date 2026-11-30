"""The database URL is validated once, and never echoed with its password."""

from __future__ import annotations

import pytest

from agentlens.domain.config import ConfigurationError
from agentlens.store.settings import DatabaseSettings, safe_target

URL = "postgresql+psycopg://agentlens:secret@127.0.0.1:5432/agentlens_test"


def test_url_is_required() -> None:
    with pytest.raises(ConfigurationError, match="AGENTLENS_DATABASE_URL"):
        DatabaseSettings.from_env({})


def test_non_postgres_url_is_rejected_without_echoing_it() -> None:
    with pytest.raises(ConfigurationError) as error:
        DatabaseSettings.from_env({"AGENTLENS_DATABASE_URL": "sqlite:///private/scratch.db"})

    assert "sqlite" in str(error.value)
    assert "private/scratch.db" not in str(error.value)


def test_defaults() -> None:
    settings = DatabaseSettings.from_env({"AGENTLENS_DATABASE_URL": URL})

    assert settings.url == URL
    assert settings.echo is False
    assert settings.connect_timeout_seconds == 3


def test_echo_and_timeout_are_read() -> None:
    settings = DatabaseSettings.from_env(
        {
            "AGENTLENS_DATABASE_URL": URL,
            "AGENTLENS_DB_ECHO": "yes",
            "AGENTLENS_DB_CONNECT_TIMEOUT_SECONDS": "9",
        }
    )

    assert settings.echo is True
    assert settings.connect_timeout_seconds == 9


def test_an_unreadable_boolean_is_an_error_not_a_guess() -> None:
    with pytest.raises(ConfigurationError, match="AGENTLENS_DB_ECHO"):
        DatabaseSettings.from_env(
            {"AGENTLENS_DATABASE_URL": URL, "AGENTLENS_DB_ECHO": "sometimes"}
        )


def test_safe_target_drops_the_password() -> None:
    target = safe_target(URL)

    assert target == "postgresql+psycopg://agentlens:***@127.0.0.1:5432/agentlens_test"
    assert "secret" not in target
