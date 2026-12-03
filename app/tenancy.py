"""Tenant resolution for every request.

One tenant per request, always: the tenant comes from the authenticated
principal, never from the payload or a client-supplied name.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import Header, HTTPException

from app.security import AuthenticationError, Principal, bearer_token, tenant_for_token


def resolve_tenant(authorization: Any = None) -> Principal:
    """Resolve the principal from an Authorization header (or header mapping).

    Raises :class:`AuthenticationError` when the token is absent or unknown.
    """
    headers = authorization
    token = bearer_token(headers)
    tenant = tenant_for_token(token)
    if not tenant:
        raise AuthenticationError("missing or invalid bearer token")
    return Principal(tenant_id=tenant, token=str(token))


def require_principal(authorization: Optional[str] = Header(default=None)) -> Principal:
    try:
        return resolve_tenant({"authorization": authorization})
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
