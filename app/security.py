"""Authentication and authorization for the HTTP surface."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from fastapi import HTTPException, Request

from app.tenancy import Principal, TenantError, resolve_tenant

WRITE_ROLES = frozenset({"owner", "platform_officer", "contractor", "customer"})


def principal_from_request(request: Request) -> Principal:
    try:
        return resolve_tenant(
            {"Authorization": request.headers.get("authorization", "")}
        )
    except TenantError as exc:
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "reason": str(exc)},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_principal(request: Request) -> Principal:
    return principal_from_request(request)


def require_role(principal: Principal, allowed: Iterable[str]) -> None:
    permitted = set(allowed)
    if principal.is_platform or permitted.intersection(principal.roles):
        return
    raise HTTPException(
        status_code=403,
        detail={"error": "forbidden", "required_roles": sorted(permitted)},
    )


def sanitize_for_log(value: Any) -> str:
    """Never echo a token or a secret in a log line or an error body."""
    text = str(value or "")
    for marker in ("authorization", "bearer", "token", "password", "secret"):
        if marker in text.lower():
            return "[redacted]"
    return text[:200]
