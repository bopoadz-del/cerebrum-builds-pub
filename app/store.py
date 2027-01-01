"""Adapter around the database block: one store for the product, opened from DATA_DIR, tables made once."""

from __future__ import annotations

import threading
from contextlib import contextmanager

from factory_stamped.store_blocks import load

from . import settings
from .errors import StoreUnavailable

_database = load("database")
Database = _database.Database
DatabaseError = _database.DatabaseError
Refused = _database.Refused
TryAgain = _database.TryAgain

_lock = threading.RLock()
_opened: dict = {}


def _open(path: str):
    try:
        database = Database(path)
        from . import schema
        schema.ensure(database)
    except Exception as exc:  # noqa: BLE001 - the store is gone or cannot be opened
        raise StoreUnavailable(f"the store is not reachable: {type(exc).__name__}: {exc}") from None
    return database


def get():
    """The product's own store, opened on first use."""
    path = settings.database_file()
    with _lock:
        opened = _opened.get("db")
        if opened is not None and _opened.get("path") == path:
            return opened
        if opened is not None:
            try:
                opened.close()
            except Exception:  # noqa: BLE001
                pass
        database = _open(path)
        _opened["db"] = database
        _opened["path"] = path
        return database


def close():
    with _lock:
        opened = _opened.pop("db", None)
        _opened.pop("path", None)
    if opened is not None:
        try:
            opened.close()
        except Exception:  # noqa: BLE001
            pass


def reset():
    close()


@contextmanager
def transaction():
    """All of it or none: the check and the write it rests on in one step of the store."""
    database = get()
    with database.transaction() as inside:
        yield inside


def healthy() -> bool:
    """True only when the product's own store answers."""
    try:
        rows = get().query("SELECT 1 AS one")
        return bool(rows) and rows[0].get("one") == 1
    except Exception:  # noqa: BLE001 - the store did not answer
        return False
