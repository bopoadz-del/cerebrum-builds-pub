"""The audit block: hash-chained entries per site team in the product's database."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from factory_stamped.store_blocks import load
from .. import config
from .. import db as dbmod

_mod = load("audit")
Trail = _mod.Trail

_lock = threading.Lock()
_trails: dict[tuple[str, str, str | None], Any] = {}


def trail() -> Any:
    url = config.database_url()
    folder = str(Path(config.data_dir()).resolve() / "audit_waiting")
    secret = config.audit_secret()
    key = (url, folder, secret)
    with _lock:
        found = _trails.get(key)
        if found is None:
            found = Trail(dbmod.get_db().engine, folder=folder, secret=secret)
            _trails[key] = found
        return found


def reset() -> None:
    with _lock:
        _trails.clear()


def log(site_team_id: Any, principal_id: str, action: str, *, resource_type: str | None = None,
        resource_id: Any = None, category: str = "site", status: str = "ok",
        details: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        return trail().record(
            str(site_team_id), principal_id or "system", action[:190],
            resource_type=resource_type, resource_id=None if resource_id is None else str(resource_id),
            category=category, status=status, details=details or {},
        )
    except Exception:
        return None


def query(site_team_id: Any, *, resource_type: str | None = None, resource_id: Any = None,
          principal_id: str | None = None, action: str | None = None, limit: int | None = 500) -> dict[str, Any]:
    try:
        return trail().read(
            str(site_team_id), resource_type=resource_type,
            resource_id=None if resource_id is None else str(resource_id),
            principal_id=principal_id, action=action, limit=limit or 500,
        )
    except Exception as exc:
        return {"events": [], "count": 0, "total": 0, "error": str(exc)}


def verify(site_team_id: Any) -> dict[str, Any]:
    try:
        return trail().verify(str(site_team_id))
    except Exception as exc:
        message = str(exc)
        if "nothing is recorded" in message:
            return {"verified": True, "records_walked": 0, "violations": []}
        return {"verified": False, "records_walked": 0, "violations": [{"violation": message}], "error": message}


def tamper_check(site_team_id: Any) -> dict[str, Any]:
    return verify(site_team_id)
