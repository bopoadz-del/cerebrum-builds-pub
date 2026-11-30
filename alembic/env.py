from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context

from app.db import database_url

config = context.config
if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name)
    except Exception:
        pass

target_metadata = None


def _url() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    return raw or database_url()


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from sqlalchemy import create_engine

    from app import db as _db

    if _db.backend_name() == "sqlite":
        _db.sqlite_path().parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(_url(), future=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
