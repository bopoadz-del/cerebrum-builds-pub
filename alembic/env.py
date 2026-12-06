"""Alembic environment for the Product Platform.

The URL is decided in one place: ``app.db`` (DATABASE_URL when present, else
the SQLite file under STORAGE_PATH). Migrations own the schema; connect()
never issues DDL.
"""

from __future__ import annotations

import os
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config


def _database_url() -> str:
    if os.getenv("DATABASE_URL"):
        from app import db

        return db._sqlalchemy_url()
    root = Path(os.getenv("STORAGE_PATH") or ".").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + str(root / "platform.db")


config.set_main_option("sqlalchemy.url", _database_url().replace("%", "%%"))
target_metadata = None


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
