"""Tenant resolution: the principal comes from the bearer token, never a payload."""

from __future__ import annotations

import os
from dataclasses import dataclass

from fastapi import HTTPException, Request

AUTH_HEADER = "Authorization"
BEARER_PREFIX = "bearer "


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    token_kind: str


def _platform_token() -> str:
    """The platform tenant's bearer token -- a REQUIRED deploy-time setting.

    Read as a subscript, never through a defaulting getter: the form declares
    the setting as required, and an absent credential fails closed (no
    principal resolves) instead of booting with a fallback token.
    """
    try:
        return (os.environ["PLATFORM_TOKEN"] or "").strip()
    except KeyError:
        return ""


def _tenant_tokens() -> dict[str, str]:
    try:
        raw = (os.environ["TENANT_TOKENS"] or "").strip()
    except KeyError:
        raw = ""
    pairs: dict[str, str] = {}
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk or ":" not in chunk:
            continue
        token, _, tenant = chunk.partition(":")
        token, tenant = token.strip(), tenant.strip()
        if token and tenant:
            pairs[token] = tenant
    return pairs


def resolve_token(token: str | None) -> Principal | None:
    """Map a bearer token to its tenant, or ``None`` when it is not one."""
    if not token:
        return None
    candidate = token.strip()
    platform = _platform_token()
    if platform and candidate == platform:
        return Principal(tenant_id="platform", token_kind="platform")
    tenant = _tenant_tokens().get(candidate)
    if tenant:
        return Principal(tenant_id=tenant, token_kind="tenant")
    return None


def bearer_from_header(value: str | None) -> str | None:
    if not value:
        return None
    lowered = value.strip()
    if not lowered.lower().startswith(BEARER_PREFIX):
        return None
    token = lowered[len(BEARER_PREFIX) :].strip()
    return token or None


def principal_from_request(request: Request) -> Principal:
    token = bearer_from_header(request.headers.get(AUTH_HEADER))
    principal = resolve_token(token)
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail="a valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return principal


def tenant_of(request: Request) -> str:
    return principal_from_request(request).tenant_id


def resolve_tenant(auth: object) -> Principal:
    """Resolve a tenant from an Authorization header or header mapping.

    Accepts the mapping a test client sends, a raw header value, or a bare
    token -- the one place other harnesses ask this module who a caller is.
    """
    token: str | None = None
    if isinstance(auth, dict):
        for key, value in auth.items():
            if str(key).lower() == "authorization":
                token = bearer_from_header(str(value))
                break
    elif isinstance(auth, str):
        token = bearer_from_header(auth) or (auth.strip() or None)
    principal = resolve_token(token)
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail="a valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return principal
