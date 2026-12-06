"""Thin wrappers over Alembic, plus the one boot-time WAL switch.

The schema is versioned; ``connect()`` never creates a table. ``upgrade_head``
is the boot path (and what the probe and tests call): it applies every
revision, then switches the SQLite file to WAL once, which is where the mode
belongs -- setting journal mode on every pooled connection races into
'database is locked'.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app import db

_LOCK = threading.RLock()
_ROOT = Path(__file__).resolve().parents[1]


def _config() -> Config:
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "alembic"))
    if os.getenv("DATABASE_URL"):
        cfg.set_main_option("sqlalchemy.url", db._sqlalchemy_url().replace("%", "%%"))
    else:
        root = Path(os.getenv("STORAGE_PATH") or ".").resolve()
        root.mkdir(parents=True, exist_ok=True)
        cfg.set_main_option("sqlalchemy.url", ("sqlite:///" + str(root / "platform.db")).replace("%", "%%"))
    return cfg


def enable_wal() -> None:
    if db.backend_name() != "sqlite":
        return
    conn = db.connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.commit()
    finally:
        try:
            conn.close()
        except Exception:
            pass


def upgrade_head() -> str:
    with _LOCK:
        command.upgrade(_config(), "head")
        enable_wal()
    return head_revision()


def upgrade_to(revision: str) -> str:
    with _LOCK:
        command.upgrade(_config(), revision)
        enable_wal()
    return revision


def downgrade(revision: str) -> str:
    with _LOCK:
        command.downgrade(_config(), revision)
        enable_wal()
    return revision


def current_revision() -> str | None:
    conn = db.connect()
    try:
        if db.backend_name() != "sqlite":
            from sqlalchemy import text

            row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        else:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return str(row[0]) if row else None
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def head_revision() -> str | None:
    return ScriptDirectory.from_config(_config()).get_current_head()
