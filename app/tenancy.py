"""Tenant resolution from the authenticated principal.

Tokens come from the deploy environment only -- never a baked literal:
``PLATFORM_TOKEN`` is the platform tenant's token and ``TENANT_TOKENS`` is a
comma-separated list of ``token:tenant`` pairs. One tenant per request; all
corpus access goes through the tenant store resolved here, never a
client-supplied name.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Mapping


class AuthError(RuntimeError):
    """No usable bearer credential on the request."""


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    principal_id: str
    role: str = "operator"


def _tenant_tokens() -> Dict[str, str]:
    out: Dict[str, str] = {}
    platform_token = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if platform_token:
        out[platform_token] = os.getenv("PLATFORM_TENANT") or "local"
    raw = (os.getenv("TENANT_TOKENS") or "").strip()
    for pair in raw.split(","):
        token, _, tenant = pair.strip().partition(":")
        if token and tenant:
            out[token] = tenant
    return out


def _header(headers: Any, name: str) -> str:
    if headers is None:
        return ""
    if isinstance(headers, Mapping):
        for key, value in headers.items():
            if str(key).lower() == name:
                return str(value or "")
        return ""
    try:
        return str(headers.get(name) or "")
    except Exception:
        return ""


def bearer_token(headers: Any) -> str:
    raw = _header(headers, "authorization").strip()
    if not raw:
        return ""
    scheme, _, token = raw.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return token.strip()


def resolve_tenant(headers: Any) -> Principal:
    token = bearer_token(headers)
    if not token:
        raise AuthError("missing bearer token")
    tenant = _tenant_tokens().get(token)
    if not tenant:
        raise AuthError("unknown bearer token")
    return Principal(tenant_id=tenant, principal_id="principal:" + tenant)


def principal_of(headers: Any) -> Principal:
    return resolve_tenant(headers)
