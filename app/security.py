"""Request-edge authentication."""

from __future__ import annotations

from fastapi import HTTPException, Request

from app.tenancy import AuthError, Principal, resolve_tenant


def principal_from(request: Request) -> Principal:
    try:
        return resolve_tenant(request.headers.get("authorization", ""))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
