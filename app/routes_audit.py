"""Manager-only audit list and chain verification for the manager's own shop,
naming every violation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app import audit_log, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


@router.get("/api/audit")
def list_audit(limit: int | None = None, before: int | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "audit.read")
    chosen = 50 if limit is None else limit
    if isinstance(chosen, bool) or chosen < 1 or chosen > 500:
        raise security.unprocessable("Field 'limit' must be a whole number from 1 to 500")
    if before is not None and before < 1:
        raise security.unprocessable("Field 'before' must be an entry number")
    try:
        found = audit_log.query(shop_id, limit=chosen, before=before)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"the audit store could not be read: {exc}")
    entries = found.get("events") or []
    return {"entries": entries, "count": len(entries), "total": found.get("total", len(entries))}


@router.get("/api/audit/verify")
def verify_audit(user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "audit.read")
    try:
        result = audit_log.verify(shop_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"the audit chain could not be verified: {exc}")
    return {
        "verified": bool(result.get("verified")),
        "records_walked": int(result.get("records_walked") or 0),
        "violations": result.get("violations") or [],
    }
