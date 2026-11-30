"""Building the engine, scoping sessions, and answering "is the database there?".

Nothing here creates tables: the schema is owned by Alembic, so a mismatch between code and
database fails loudly instead of being papered over by `create_all`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from agentlens.store.settings import DatabaseSettings, safe_target

MAX_ERROR_CHARS = 400


def engine_for(settings: DatabaseSettings) -> Engine:
    """One engine per process. `pool_pre_ping` keeps a recycled connection from failing a run."""
    return create_engine(
        settings.url,
        echo=settings.echo,
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.connect_timeout_seconds},
    )


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Commit on success, roll back on failure, always close."""
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def probe(settings: DatabaseSettings) -> dict[str, Any]:
    """Open one connection and report the outcome. Never raises: the caller is a health check."""
    target = safe_target(settings.url)
    engine = engine_for(settings)
    try:
        with engine.connect() as connection:
            version = connection.execute(
                text("select current_setting('server_version')")
            ).scalar_one()
        return {
            "configured": True,
            "reachable": True,
            "target": target,
            "server_version": str(version),
            "error": None,
        }
    except SQLAlchemyError as exc:
        return {
            "configured": True,
            "reachable": False,
            "target": target,
            "server_version": None,
            "error": _brief(exc),
        }
    finally:
        engine.dispose()


def _brief(exc: BaseException) -> str:
    line = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return line[:MAX_ERROR_CHARS]


__all__ = ["engine_for", "probe", "session_factory", "session_scope"]
