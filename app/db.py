"""Opens the database block and gives tenant-scoped access objects."""

from __future__ import annotations

import threading
from typing import Any

from factory_stamped.store_blocks import load

from . import config

Database = load("database").Database
Refused = load("database").Refused
DatabaseError = load("database").DatabaseError
TryAgain = load("database").TryAgain

_lock = threading.Lock()
_instances: dict[str, Any] = {}
_initialized: set[str] = set()


def get_db() -> Any:
    url = config.database_url()
    with _lock:
        db = _instances.get(url)
        if db is None:
            db = Database(url, pool_size=10)
            _instances[url] = db
        return db


def reset_db() -> None:
    """Drop cached handles (used when settings are reloaded in tests)."""
    global _lock
    with _lock:
        for db in _instances.values():
            try:
                db.close()
            except Exception:
                pass
        _instances.clear()
        _initialized.clear()


def ensure_initialized() -> Any:
    db = get_db()
    url = config.database_url()
    with _lock:
        if url in _initialized:
            return db
    from .init_db import create_tables

    create_tables(db)
    with _lock:
        _initialized.add(url)
    return db


def scoped(db: Any, site_team_id: Any) -> Any:
    return db.only(site_team_id=site_team_id)


def retry(operation, attempts: int = 4):
    """Run one database-block operation, trying again when another change was in the way."""
    last = None
    for _ in range(attempts):
        try:
            return operation()
        except TryAgain as exc:
            last = exc
    raise last if last is not None else RuntimeError("retry failed")
