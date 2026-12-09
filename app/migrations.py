"""Alembic wrappers used at boot and by the tests.

The schema belongs to Alembic: ``upgrade_head`` is the only path that creates
tables. It also switches a SQLite file to WAL once, so ``store.connect`` does
not race every connection into a journal-mode change.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = ROOT / "alembic.ini"


def _config():
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    return cfg


def upgrade_head() -> None:
    from alembic import command

    command.upgrade(_config(), "head")
    try:
        from app import store

        store.enable_wal()
    except Exception:
        pass


def upgrade_to(revision: str) -> Optional[str]:
    from alembic import command

    command.upgrade(_config(), revision)
    return current_revision()


def downgrade(revision: str) -> Optional[str]:
    from alembic import command

    command.downgrade(_config(), revision)
    return current_revision()


def current_revision() -> Optional[str]:
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    from app import db

    url = db.database_url() or ("sqlite:///" + str(db.sqlite_path()))
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            return context.get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> Optional[str]:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(_config()).get_current_head()
