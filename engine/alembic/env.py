"""Alembic environment: the URL comes from the environment, the metadata from the models."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from agentlens.domain.config import ConfigurationError
from agentlens.store.models import Base
from agentlens.store.settings import ENV_DATABASE_URL

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def database_url() -> str:
    """`-x db_url=` wins over the environment, so a test can migrate one database and not another."""
    override = context.get_x_argument(as_dictionary=True).get("db_url")
    if override:
        return override
    url = (os.environ.get(ENV_DATABASE_URL) or "").strip()
    if not url:
        raise ConfigurationError(
            f"{ENV_DATABASE_URL} is not set; export it or pass -x db_url=postgresql+psycopg://..."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        compare_server_default=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
