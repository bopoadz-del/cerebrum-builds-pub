"""Tenant resolution from the authenticated principal.

Never from a payload or a client-supplied tenant name: the tenant comes from
the token the request presented, through ``app.security``.
"""

from __future__ import annotations

from typing import Any, Optional

from app.security import AuthenticationError, Principal, authenticate


def resolve_tenant(authorization: Any) -> Principal:
    if isinstance(authorization, Principal):
        return authorization
    if isinstance(authorization, str):
        return authenticate(authorization)
    header = None
    try:
        header = authorization.headers.get("authorization")
    except Exception:
        header = None
    return authenticate(header)


def tenant_of(authorization: Any) -> str:
    return resolve_tenant(authorization).tenant_id


__all__ = ["AuthenticationError", "Principal", "resolve_tenant", "tenant_of"]
