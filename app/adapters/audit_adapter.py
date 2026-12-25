"""Adapter over the vendored audit block's hash-chained trail."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any

from app import config
from app.errors import ApiError
from app.adapters import database_adapter as db

_VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "blocks" / "audit"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

from audit_trail_core import Trail, NotSaved, Refused  # noqa: E402

_LOCK = threading.RLock()
_TRAIL: Trail | None = None
_TRAIL_KEY: tuple[str, str | None, str] | None = None


def get_trail() -> Trail:
    global _TRAIL, _TRAIL_KEY
    engine = db.get_engine()
    db.ensure_schema(engine)
    secret = config.audit_chain_secret()
    folder = str(config.data_dir() / "audit_waiting")
    key = (db.engine_key(engine), secret, folder)
    with _LOCK:
        if _TRAIL is not None and _TRAIL_KEY == key:
            return _TRAIL
        try:
            _TRAIL = Trail(engine, folder=folder, secret=secret)
            _TRAIL_KEY = key
            return _TRAIL
        except Refused as exc:
            raise ApiError(503, f"the audit trail is not available: {exc}") from exc


def record(
    tenant_id: str,
    principal_id: str,
    action: str,
    when: Any = None,
    *,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
    status: str = "ok",
    category: str = "system",
    kind: str = "log",
) -> dict[str, Any]:
    trail = get_trail()
    try:
        when_value = when if when is not None else __import__("app.money", fromlist=["business_now_iso"]).business_now_iso()
        return trail.record(
            tenant_id,
            principal_id,
            action,
            when_value,
            resource_type=resource_type,
            resource_id=resource_id,
            category=category,
            status=status,
            details=details,
            kind=kind,
        )
    except (Refused, NotSaved) as exc:
        raise ApiError(503, f"the audit trail did not save the entry: {exc}") from exc


def read(
    tenant_id: str,
    *,
    principal_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    since: Any = None,
    until: Any = None,
    limit: int | None = 100,
) -> dict[str, Any]:
    trail = get_trail()
    try:
        return trail.read(
            tenant_id,
            principal_id=principal_id,
            resource_type=resource_type,
            resource_id=resource_id,
            since=since,
            until=until,
            limit=limit,
        )
    except Refused as exc:
        raise ApiError(422, str(exc)) from exc


def verify(tenant_id: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    trail = get_trail()
    try:
        return trail.verify(tenant_id, known)
    except Refused as exc:
        message = str(exc)
        if "nothing is recorded" in message:
            return {"verified": True, "records_walked": 0, "violations": [], "last": None, "not_seen": []}
        raise ApiError(422, message) from exc


def reset_cache() -> None:
    global _TRAIL, _TRAIL_KEY
    with _LOCK:
        _TRAIL = None
        _TRAIL_KEY = None
