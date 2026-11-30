"""Authentication and approval-principal checks.

Every /v1 route requires a bearer that resolves to a tenant (401 without
one). Approval fields name a principal the platform's configuration
declares; a free-text approver is refused.
"""

from __future__ import annotations

import os
from typing import Optional

from fastapi import HTTPException, Request

from app.tenancy import Tenant, Unauthenticated, resolve_tenant


def require_principal(request: Request) -> Tenant:
    try:
        return resolve_tenant(request.headers.get("authorization"))
    except Unauthenticated as exc:
        raise HTTPException(
            status_code=401,
            detail={"ok": False, "error": str(exc), "error_kind": "unauthorized"},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def approved_principals() -> set:
    raw = os.getenv("APPROVED_PRINCIPALS") or ""
    return {part.strip() for part in raw.split(",") if part.strip()}


def principal_is_authorized(name: Optional[str]) -> bool:
    """True only when the named principal is configured on this platform."""
    candidate = (name or "").strip()
    return bool(candidate) and candidate in approved_principals()
