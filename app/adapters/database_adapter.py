"""The product's table store.

Opens the store named by DATABASE_URL, or DATA_DIR/app.db when that is unset,
creates the product's tables once, and gives transactional helpers.  Money is
kept as exact decimal text and every tenanted read is filtered by tenant_id.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app import config
from app import schema

_LOCK = threading.RLock()
_ENGINE: Engine | None = None
_ENGINE_KEY: str | None = None
_INITIALISED: set[str] = set()


def new_id(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def now_iso() -> str:
    from app.money import business_now_iso
    return business_now_iso()


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def json_loads(raw: str | None, default: Any = None) -> Any:
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return default


def _setting_key() -> tuple[str, str | None]:
    url = config.database_url()
    if url:
        return ("url", url)
    return ("data", str(config.data_dir()))


def _resolve_setting(create_dirs: bool = True) -> tuple[str, str, bool]:
    """Return (sqlalchemy_url, key, is_sqlite)."""
    url = config.database_url()
    if url:
        text_url = url.strip()
        if "://" not in text_url:
            p = Path(text_url)
            if create_dirs:
                p.parent.mkdir(parents=True, exist_ok=True)
            return (f"sqlite:///{p}", text_url, True)
        try:
            parsed = make_url(text_url)
            if parsed.drivername in ("postgres", "postgresql"):
                parsed = parsed.set(drivername="postgresql+psycopg")
                text_url = parsed.render_as_string(hide_password=False)
        except Exception as exc:  # noqa: BLE001
            raise SQLAlchemyError(f"the database address cannot be read: {type(exc).__name__}") from exc
        is_sqlite = parsed.get_backend_name() == "sqlite"
        if is_sqlite:
            place = parsed.database
            if place and place != ":memory:" and not place.startswith("file:"):
                parent = Path(place).parent
                if create_dirs:
                    parent.mkdir(parents=True, exist_ok=True)
        return (text_url, text_url, is_sqlite)
    d = config.data_dir()
    if create_dirs:
        d.mkdir(parents=True, exist_ok=True)
    p = d / "app.db"
    return (f"sqlite:///{p}", str(p), True)


def _make_engine(url: str, sqlite: bool, *, fast_fail: bool = False) -> Engine:
    if sqlite:
        timeout = 2 if fast_fail else 30
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": timeout},
            pool_pre_ping=True,
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):  # noqa: ANN001
            try:
                cur = dbapi_conn.cursor()
                cur.execute(f"PRAGMA busy_timeout={timeout * 1000}")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
            except Exception:  # noqa: BLE001
                pass
        return engine
    args = {"connect_args": {"connect_timeout": 2 if fast_fail else 5}}
    return create_engine(url, pool_pre_ping=True, future=True, **args)


def get_engine() -> Engine:
    global _ENGINE, _ENGINE_KEY
    key = "|".join(str(x) for x in _setting_key())
    with _LOCK:
        if _ENGINE is not None and _ENGINE_KEY == key:
            return _ENGINE
        url, url_key, sqlite = _resolve_setting(create_dirs=True)
        engine = _make_engine(url, sqlite)
        if _ENGINE is not None:
            try:
                _ENGINE.dispose()
            except Exception:  # noqa: BLE001
                pass
        _ENGINE = engine
        _ENGINE_KEY = key
        return engine


def engine_key(engine: Engine) -> str:
    return f"{engine.url.render_as_string(hide_password=True)}|{id(engine)}"


def ensure_schema(engine: Engine | None = None) -> None:
    engine = engine or get_engine()
    key = engine_key(engine)
    with _LOCK:
        if key in _INITIALISED:
            return
        schema.metadata.create_all(engine)
        _INITIALISED.add(key)


def init_db() -> Engine:
    engine = get_engine()
    ensure_schema(engine)
    return engine


def health() -> tuple[bool, str]:
    """True only when the configured store answers and carries the product's tables."""
    try:
        url, _key, sqlite = _resolve_setting(create_dirs=True)
        engine = _make_engine(url, sqlite, fast_fail=True)
        try:
            schema.metadata.create_all(engine)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM tenants LIMIT 1"))
            return True, "the store answers"
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001
        return False, f"the store cannot be reached: {type(exc).__name__}: {str(exc)[:180]}"


def reset_caches() -> None:
    """Used by tests and bootstrap code when a new store setting is supplied."""
    global _ENGINE, _ENGINE_KEY
    with _LOCK:
        if _ENGINE is not None:
            try:
                _ENGINE.dispose()
            except Exception:  # noqa: BLE001
                pass
        _ENGINE = None
        _ENGINE_KEY = None
        _INITIALISED.clear()


@contextmanager
def connect():
    engine = get_engine()
    ensure_schema(engine)
    with engine.connect() as conn:
        yield conn


@contextmanager
def transaction():
    engine = get_engine()
    ensure_schema(engine)
    with engine.begin() as conn:
        yield conn


def rows(result) -> list[dict[str, Any]]:
    return [dict(row) for row in result.mappings().all()]


def first(result) -> dict[str, Any] | None:
    row = result.mappings().first()
    return None if row is None else dict(row)


def idempotency_get(conn, tenant_id: str, scope: str, key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    found = first(
        conn.execute(
            schema.idempotency_keys.select().where(
                schema.idempotency_keys.c.tenant_id == tenant_id,
                schema.idempotency_keys.c.scope == scope,
                schema.idempotency_keys.c.key == key,
            )
        )
    )
    if not found:
        return None
    return json_loads(found["response_json"], {})


def idempotency_put(conn, tenant_id: str, scope: str, key: str | None, response: dict[str, Any]) -> None:
    if not key:
        return
    conn.execute(
        schema.idempotency_keys.insert().values(
            id=new_id("idem"),
            tenant_id=tenant_id,
            scope=scope,
            key=key,
            response_json=json_dumps(response),
            created_at=now_iso(),
        )
    )


def idempotent_tx(
    tenant_id: str,
    scope: str,
    key: str | None,
    fn: Callable[[Any], dict[str, Any]],
    *,
    attempts: int = 5,
) -> tuple[dict[str, Any], bool]:
    """Run fn in one transaction with a per-tenant idempotency key.

    Returns (response, created).  A repeated key returns the first response and
    never runs fn again.  A write collision or busy store is retried briefly.
    """
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            with transaction() as conn:
                cached = idempotency_get(conn, tenant_id, scope, key)
                if cached is not None:
                    return cached, False
                response = fn(conn)
                idempotency_put(conn, tenant_id, scope, key, response)
                return response, True
        except OperationalError as exc:
            last_error = exc
            message = str(exc).lower()
            if ("locked" in message or "busy" in message or "could not serialize" in message) and attempt < attempts - 1:
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
        except IntegrityError as exc:
            last_error = exc
            # Another writer may have saved the same idempotency key a moment ago.
            if key:
                try:
                    with connect() as conn:
                        cached = idempotency_get(conn, tenant_id, scope, key)
                    if cached is not None:
                        return cached, False
                except Exception:  # noqa: BLE001
                    pass
            if "idempotency" in str(exc).lower() and attempt < attempts - 1:
                time.sleep(0.05)
                continue
            raise
    if last_error is not None:
        raise last_error
    raise RuntimeError("the transaction did not run")
