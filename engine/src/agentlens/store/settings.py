"""Where the database is, read from the environment and validated once.

The URL is never echoed back: it carries a password, and error messages end up in logs and in the
`/v1/health` payload. `safe_target` is what the console and the health check may show.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.engine import make_url

from agentlens.domain.config import ConfigurationError

ENV_DATABASE_URL = "AGENTLENS_DATABASE_URL"
ENV_DB_ECHO = "AGENTLENS_DB_ECHO"
ENV_DB_CONNECT_TIMEOUT = "AGENTLENS_DB_CONNECT_TIMEOUT_SECONDS"

DEFAULT_CONNECT_TIMEOUT_SECONDS = 3
POSTGRES_SCHEMES = ("postgresql+psycopg", "postgresql")


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """Validated connection settings. Construct through `from_env`."""

    url: str
    echo: bool
    connect_timeout_seconds: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> DatabaseSettings:
        values = dict(os.environ if env is None else env)

        url = (values.get(ENV_DATABASE_URL) or "").strip()
        if not url:
            raise ConfigurationError(
                f"database is not configured; set {ENV_DATABASE_URL} "
                "(see scripts/env.example.ps1; CI gets it from Jenkins)"
            )
        try:
            parsed = make_url(url)
        except Exception as exc:  # SQLAlchemy raises ArgumentError for a malformed URL
            raise ConfigurationError(f"{ENV_DATABASE_URL} is not a usable URL: {exc}") from exc
        if parsed.drivername not in POSTGRES_SCHEMES:
            raise ConfigurationError(
                f"{ENV_DATABASE_URL} must be a PostgreSQL URL "
                f"(postgresql+psycopg://...), got {parsed.drivername}://"
            )
        if not parsed.database:
            raise ConfigurationError(f"{ENV_DATABASE_URL} must name a database")

        echo = _read_bool(values, ENV_DB_ECHO, default=False)
        timeout = _read_int(
            values,
            ENV_DB_CONNECT_TIMEOUT,
            DEFAULT_CONNECT_TIMEOUT_SECONDS,
            minimum=1,
        )
        return cls(url=url, echo=echo, connect_timeout_seconds=timeout)


def safe_target(url: str) -> str:
    """The URL with the password removed, safe to log and to return over HTTP."""
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:  # an unparseable URL has no safe rendering
        return "<unparseable database url>"


def _read_bool(values: Mapping[str, str], name: str, *, default: bool) -> bool:
    raw = (values.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigurationError(f"{name} must be true or false, got {raw!r}")


def _read_int(values: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    raw = (values.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a whole number, got {raw!r}") from exc
    if value < minimum:
        raise ConfigurationError(f"{name} must be >= {minimum}, got {value}")
    return value


__all__ = [
    "ENV_DATABASE_URL",
    "ENV_DB_CONNECT_TIMEOUT",
    "ENV_DB_ECHO",
    "DatabaseSettings",
    "safe_target",
]
