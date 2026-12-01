"""Authentication and tenant resolution.

The platform token is a deploy setting, never a literal. A request without a
valid bearer token is 401 before any route body runs; a token mapped in
``TENANT_TOKENS`` acts as that tenant, and every store call is scoped to it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping, Optional


class Unauthorized(RuntimeError):
    """No valid platform token was presented."""


@dataclass(frozen=True)
class Tenant:
    tenant_id: str
    principal: str


def _header(headers: Optional[Mapping[str, Any]], name: str) -> str:
    if not headers:
        return ""
    for key, value in headers.items():
        if str(key).lower() == name:
            return str(value)
    return ""


def _tokens() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in (os.getenv("TENANT_TOKENS") or "").split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        token, _, tenant = entry.partition(":")
        token = token.strip()
        tenant = tenant.strip()
        if token and tenant:
            mapping[token] = tenant
    return mapping


def platform_token() -> str:
    """The deploy's operator token, or ``""`` when the deploy binds only
    per-tenant tokens (``TENANT_TOKENS``) and no operator token."""
    return (os.getenv("PLATFORM_TOKEN") or "").strip()


def bearer(headers: Optional[Mapping[str, Any]]) -> str:
    raw = _header(headers, "authorization").strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return ""


def resolve_tenant(headers: Optional[Mapping[str, Any]]) -> Tenant:
    token = bearer(headers)
    if not token:
        raise Unauthorized("missing bearer token")
    tenant_id = _tokens().get(token)
    if tenant_id:
        return Tenant(tenant_id, "tenant-operator")
    operator_token = platform_token()
    if not operator_token:
        raise Unauthorized("PLATFORM_TOKEN is not configured")
    if token == operator_token:
        return Tenant(os.getenv("PLATFORM_TENANT") or "local", "operator")
    raise Unauthorized("unknown platform token")
