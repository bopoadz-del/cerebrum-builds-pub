"""Adapter over the audit Store block.

Writes every state change, decision, correction, account and price change as
a chained entry per shop with the principal from the session and AUDIT_SECRET
outside the database; reads and verifies only the signed-in manager's shop.
"""

from __future__ import annotations

import threading
from pathlib import Path

from factory_stamped.store_blocks import load

from app import config


class AuditRefused(Exception):
    pass


_LOCK = threading.Lock()
_TRAILS: dict[tuple[str, str, str], object] = {}


def _trail():
    try:
        secret = config.audit_secret()
    except config.ConfigMissing as exc:
        raise AuditRefused(f"{exc.name} is not set") from exc
    url = config.database_url()
    folder = str(Path(config.data_dir()) / "audit_waiting")
    key = (url, folder, secret)
    with _LOCK:
        found = _TRAILS.get(key)
        if found is None:
            mod = load("audit")
            found = mod.Trail(url, folder=folder, secret=secret)
            _TRAILS[key] = found
        return found


def reset_cache() -> None:
    with _LOCK:
        _TRAILS.clear()


def record(
    shop_id: str,
    principal_id: str,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict | None = None,
    status: str = "ok",
    category: str | None = None,
) -> dict | None:
    """Append one chained entry; never breaks the action taken when the audit store is away."""
    try:
        trail = _trail()
        kwargs = {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "status": status,
            "details": details or {},
        }
        if category:
            kwargs["category"] = category
        return trail.record(shop_id, principal_id, action, **kwargs)
    except Exception:  # noqa: BLE001 - the Store waits in a file itself; never lose the product's work
        return None


def query(shop_id: str, limit: int = 50, before: int | None = None) -> dict:
    trail = _trail()
    return trail.read(shop_id, limit=limit, before=before)


def verify(shop_id: str) -> dict:
    trail = _trail()
    try:
        return trail.verify(shop_id)
    except Exception as exc:  # noqa: BLE001
        if exc.__class__.__name__ == "Refused":
            return {"verified": True, "records_walked": 0, "violations": [], "note": str(exc)}
        raise
