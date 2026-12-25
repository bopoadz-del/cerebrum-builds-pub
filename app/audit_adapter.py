"""Adapter over the audit block: a tamper-evident, per-customer chain of who did what and when.

Every create, change, correction, close and decision is logged with the tenant and the
signed-in person from the product's own sign-in. Entries are never deleted. The signing
secret is the product's deploy secret, kept outside the database.
"""

from __future__ import annotations

import os
import re
import threading
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from factory_stamped import store_blocks
from fastapi import APIRouter, Depends

from . import config
from .errors import ProductError, forbidden, unavailable
from .scope import Viewer, require_owner


def _audit_module():
    return store_blocks.load("audit")


_audit = _audit_module()
Trail = _audit.Trail

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {"key": None, "trail": None}

router = APIRouter()


def _trail() -> Any:
    url = config.database_url()
    folder = os.path.join(config.data_dir(), "audit_waiting")
    secret = config.auth_secret()
    key = (url, folder, secret)
    with _LOCK:
        if _STATE["trail"] is None or _STATE["key"] != key:
            _STATE["trail"] = _audit_module().Trail(url, folder=folder, secret=secret)
            _STATE["key"] = key
        return _STATE["trail"]


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def log(
    tenant_id: str,
    principal_id: str,
    action_name: str,
    *,
    resource_type: str | None = None,
    resource_id: Any = None,
    details: dict[str, Any] | None = None,
    status: str = "ok",
    category: str | None = None,
    when: str | None = None,
) -> dict[str, Any]:
    try:
        entry = _trail().record(
            tenant_id, principal_id, action_name,
            resource_type=resource_type or (category or "system"),
            resource_id=None if resource_id is None else str(resource_id),
            category=category or resource_type or "system",
            status=status,
            details=_plain(details) if details is not None else None,
            **({"when": when} if when else {}),
        )
        return entry
    except Exception as exc:
        raise unavailable(f"the audit entry could not be saved: {exc}") from exc


def query(
    tenant_id: str,
    *,
    resource_type: str | None = None,
    resource_id: Any = None,
    action_name: str | None = None,
    principal_id: str | None = None,
    limit: int | None = 200,
) -> dict[str, Any]:
    try:
        return _trail().read(
            tenant_id,
            resource_type=resource_type,
            resource_id=None if resource_id is None else str(resource_id),
            action=action_name,
            principal_id=principal_id,
            limit=limit,
        )
    except Exception as exc:
        raise unavailable(f"the audit trail could not be read: {exc}") from exc


def verify_chain(tenant_id: str) -> dict[str, Any]:
    try:
        return _trail().verify(tenant_id)
    except Exception as exc:
        if "nothing is recorded" in str(exc):
            return {"verified": True, "records_walked": 0, "violations": []}
        raise unavailable(f"the audit chain could not be verified: {exc}") from exc


@router.get("/audit/verify")
def verify_route(viewer: Viewer = Depends(__import__("app.auth", fromlist=["require_viewer"]).require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "fleet.manage")
    proof = verify_chain(viewer.tenant_id)
    return {
        "verified": bool(proof.get("verified")),
        "records_walked": int(proof.get("records_walked") or 0),
        "violations": proof.get("violations") or [],
    }
