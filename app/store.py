"""Adapter to the database block: tables, tenant-scoped reads, atomic transactions, retries, health."""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from factory_stamped.store_blocks import load

from .config import get_settings
from .errors import AppError, not_found

_dbmod = load("database")
Database = _dbmod.Database
Refused = _dbmod.Refused
DatabaseError = _dbmod.DatabaseError
TryAgain = _dbmod.TryAgain

_lock = threading.Lock()
_store: Optional["Store"] = None
_schema_done = False


def is_try_again(exc: BaseException) -> bool:
    return isinstance(exc, TryAgain) or isinstance(exc, DatabaseError) and "try" in str(exc).lower() and "again" in str(exc).lower()


class Store:
    def __init__(self, setting: str) -> None:
        self.setting = setting
        self.db: Any = None
        self.error: Optional[str] = None
        self.backend = "unavailable"
        try:
            self.db = Database(setting, pool_size=20)
            self.backend = self.db.backend
        except Exception as exc:  # database file folder not writable, bad URL
            self.error = f"{type(exc).__name__}: {exc}"

    def _need(self) -> Any:
        if self.db is None:
            raise AppError(503, f"database is not available: {self.error or 'not configured'}")
        return self.db

    def ensure_schema(self) -> bool:
        global _schema_done
        db = self._need()
        from .schema import ensure_schema
        try:
            ensure_schema(db)
            _schema_done = True
            return True
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def health(self) -> dict[str, Any]:
        if self.db is None:
            return {"healthy": False, "backend": "unavailable", "error": self.error}
        try:
            tables = self.db.list_tables()
            return {"healthy": True, "backend": self.backend, "tables": len(tables)}
        except Exception as exc:
            return {"healthy": False, "backend": "unavailable", "error": f"{type(exc).__name__}: {exc}"}

    def _wrap(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except TryAgain as exc:
            raise AppError(409, f"another change is in the way; nothing was saved: {exc}") from exc
        except Refused as exc:
            raise AppError(422, str(exc)) from exc
        except DatabaseError as exc:
            raise AppError(503, f"the database could not be used: {exc}") from exc

    def read(self, table: str, where: Optional[dict[str, Any]] = None, order: Any = None,
             limit: Optional[int] = None, offset: int = 0) -> list[dict[str, Any]]:
        return self._wrap(self._need().read, table, where, order, limit, offset)

    def get(self, table: str, key: Any) -> Optional[dict[str, Any]]:
        return self._wrap(self._need().get, table, key)

    def insert(self, table: str, values: dict[str, Any]) -> Any:
        return self._wrap(self._need().insert, table, values)

    def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        return self._wrap(self._need().update, table, values, where)

    def delete(self, table: str, where: dict[str, Any]) -> int:
        return self._wrap(self._need().delete, table, where)

    def count(self, table: str, where: Optional[dict[str, Any]] = None) -> int:
        return self._wrap(self._need().count, table, where)

    def query(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        return self._wrap(self._need().query, sql, params)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        db = self._need()
        with db.transaction() as t:
            yield t

    def require_one(self, table: str, row_id: str, customer_id: str, what: str = "record") -> dict[str, Any]:
        row = self.get(table, row_id)
        if not row or row.get("customer_id") != customer_id:
            raise not_found(what)
        return row


def store() -> Store:
    global _store, _schema_done
    with _lock:
        if _store is None:
            settings = get_settings()
            try:
                settings.ensure_dirs()
            except Exception:
                pass
            _store = Store(settings.database_setting)
            if _store.db is not None:
                try:
                    _store.ensure_schema()
                except Exception:
                    pass
        return _store


def reset_store() -> None:
    global _store, _schema_done
    with _lock:
        if _store is not None and _store.db is not None:
            try:
                _store.db.close()
            except Exception:
                pass
        _store = None
        _schema_done = False


# a small helper used by state/idempotency (kept for callers that want a wrapper)
wrap_try_again = is_try_again
