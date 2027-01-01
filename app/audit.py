"""Adapter around the audit block: an append-only hash chain for each shop, read and verified by its own manager."""

from __future__ import annotations

import os
import threading

from fastapi import APIRouter, Header

from factory_stamped.store_blocks import load

from . import settings, store
from .errors import AppError, Conflict, Forbidden, NotFound, SettingMissing, StoreUnavailable

_block = load("audit")
Trail = _block.Trail
AuditRefused = _block.Refused
NotSaved = _block.NotSaved

_lock = threading.RLock()
_instance: dict = {}

router = APIRouter()


def trail():
    engine = store.get().engine
    folder = os.path.join(settings.data_dir(), "audit_waiting")
    with _lock:
        made = _instance.get("trail")
        if made is not None and made.engine is engine and made.folder == folder:
            return made
        made = Trail(engine, folder=folder)
        _instance["trail"] = made
        return made


def reset() -> None:
    with _lock:
        _instance.clear()


def record(shop_id: str, principal_id: str, action: str, *, resource_type: str | None = None,
           resource_id: str | None = None, details: dict | None = None, status: str = "ok") -> dict:
    """Write one entry: who, what and when. An entry without who, what or when is refused by the block."""
    if not principal_id:
        raise AppError("an audit entry needs who did it", status=400)
    if not action:
        raise AppError("an audit entry needs what was done", status=400)
    try:
        return trail().record(shop_id, principal_id, action, resource_type=resource_type,
                              resource_id=resource_id, details=details or {}, status=status)
    except AuditRefused as exc:
        raise AppError(str(exc), status=422) from None
    except NotSaved:
        raise StoreUnavailable("the audit trail could not be written") from None


def read(shop_id: str, limit: int = 100, before: int | None = None) -> dict:
    try:
        return trail().read(shop_id, limit=limit, before=before)
    except AuditRefused as exc:
        raise AppError(str(exc), status=422) from None


def verify(shop_id: str) -> dict:
    try:
        return trail().verify(shop_id)
    except AuditRefused as exc:
        raise Conflict(str(exc)) from None


def _caller(authorization: str | None):
    from . import deps
    caller = deps.caller_from_header(authorization)
    if not (caller.role == "manager" or deps.rbac.allowed(caller.role, "audit.read")):
        raise Forbidden("only the shop manager reads the audit trail")
    return caller


@router.get("/api/audit")
async def get_audit(authorization: str | None = Header(default=None), limit: int = 100, before: int | None = None):
    caller = _caller(authorization)
    limit = max(1, min(500, limit if isinstance(limit, int) else 100))
    found = read(caller.shop_id, limit=limit, before=before)
    return {"events": found.get("events", []), "count": found.get("count", 0), "total": found.get("total", 0)}


@router.get("/api/audit/verify")
async def get_audit_verify(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    proof = verify(caller.shop_id)
    return {
        "verified": bool(proof.get("verified")),
        "records_walked": int(proof.get("records_walked") or 0),
        "violations": proof.get("violations") or [],
    }
