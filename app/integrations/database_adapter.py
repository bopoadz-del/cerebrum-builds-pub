"""Adapter over the pulled database block: current settings on every call, scoped rows and atomic transactions."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from factory_stamped.store_blocks import load

from app.config import settings
from app.core.errors import AppError, unavailable

_db_block = load("database")
Database = _db_block.Database
DatabaseError = _db_block.DatabaseError
Refused = _db_block.Refused
TryAgain = _db_block.TryAgain

_MAX_TRIES = 8


def is_unique_error(error: BaseException) -> bool:
    text = str(error).lower()
    return "unique" in text or "duplicate" in text or "constraint failed" in text


def _error_status(error: BaseException) -> AppError:
    if is_unique_error(error):
        return AppError(409, "That record already exists")
    return unavailable("The product store could not be reached")


def open_database() -> Database:
    url = settings.database_url()
    if not url:
        raise unavailable("DATA_DIR or DATABASE_URL is not set")
    try:
        return Database(url)
    except Exception as exc:  # noqa: BLE001 - the store itself refused or could not be opened
        raise _error_status(exc) from exc


def health() -> bool:
    """A real connection to the product store, never a cached or canned healthy answer."""
    try:
        db = open_database()
        try:
            db.list_tables()
        finally:
            db.close()
        return True
    except Exception:  # noqa: BLE001 - every store or schema error means unhealthy
        return False


def read_rows(
    table: str,
    where: dict[str, Any] | None = None,
    *,
    order: str | list[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
    customer_id: str | None = None,
) -> list[dict[str, Any]]:
    db = open_database()
    try:
        target = db.only(customer_id=customer_id) if customer_id is not None else db
        return target.read(table, where, order, limit, offset)
    except (Refused, DatabaseError) as exc:
        raise _error_status(exc) from exc
    finally:
        db.close()


def insert_row(table: str, values: dict[str, Any], *, customer_id: str | None = None) -> Any:
    db = open_database()
    try:
        target = db.only(customer_id=customer_id) if customer_id is not None else db
        return target.insert(table, values)
    except (Refused, DatabaseError) as exc:
        raise _error_status(exc) from exc
    finally:
        db.close()


def update_rows(
    table: str,
    values: dict[str, Any],
    where: dict[str, Any],
    *,
    customer_id: str | None = None,
) -> int:
    db = open_database()
    try:
        target = db.only(customer_id=customer_id) if customer_id is not None else db
        return target.update(table, values, where)
    except (Refused, DatabaseError) as exc:
        raise _error_status(exc) from exc
    finally:
        db.close()


def delete_rows(table: str, where: dict[str, Any], *, customer_id: str | None = None) -> int:
    db = open_database()
    try:
        target = db.only(customer_id=customer_id) if customer_id is not None else db
        return target.delete(table, where)
    except (Refused, DatabaseError) as exc:
        raise _error_status(exc) from exc
    finally:
        db.close()


def count_rows(table: str, where: dict[str, Any] | None = None, *, customer_id: str | None = None) -> int:
    db = open_database()
    try:
        target = db.only(customer_id=customer_id) if customer_id is not None else db
        return target.count(table, where)
    except (Refused, DatabaseError) as exc:
        raise _error_status(exc) from exc
    finally:
        db.close()


@contextmanager
def transaction(customer_id: str) -> Iterator[Any]:
    """One transaction; callers that need try_again retries use run_and_retry."""
    db = open_database()
    try:
        with db.transaction() as t:
            yield t.only(customer_id=customer_id)
    except (Refused, DatabaseError) as exc:
        if is_unique_error(exc):
            raise AppError(409, "That record already exists") from exc
        raise _error_status(exc) from exc
    finally:
        db.close()


def run_and_retry(function: Callable[[Any], Any], customer_id: str) -> Any:
    """Run one check-and-change inside one transaction, retrying try_again without repeating a committed change."""
    for attempt in range(_MAX_TRIES):
        db = open_database()
        try:
            with db.transaction() as t:
                return function(t.only(customer_id=customer_id))
        except TryAgain:
            if attempt == _MAX_TRIES - 1:
                raise AppError(503, "The database is busy; please try again")
            time.sleep(0.02 * (attempt + 1))
        except (Refused, DatabaseError) as exc:
            if is_unique_error(exc):
                raise AppError(409, "That record already exists") from exc
            raise _error_status(exc) from exc
        finally:
            db.close()
    raise AppError(503, "The database is busy; please try again")
