"""One tenant per request, resolved from the authenticated principal."""

from __future__ import annotations

import os
from dataclasses import dataclass, field as dc_field
from typing import Any, Dict, Iterable, List, Optional

PLATFORM_TENANT = "local"


class TenantError(Exception):
    """Authentication or tenant resolution failed."""


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    token: str
    roles: List[str] = dc_field(default_factory=list)
    is_platform: bool = False


def _header_token(authorization: Any) -> str:
    if isinstance(authorization, dict):
        raw = (
            authorization.get("Authorization")
            or authorization.get("authorization")
            or ""
        )
    else:
        raw = authorization or ""
    text = str(raw).strip()
    if text.lower().startswith("bearer "):
        return text[7:].strip()
    return text


def _tenant_tokens() -> Dict[str, str]:
    raw = (os.getenv("TENANT_TOKENS") or "").strip()
    mapping: Dict[str, str] = {}
    for entry in raw.split(","):
        piece = entry.strip()
        if not piece or ":" not in piece:
            continue
        token, _, tenant = piece.partition(":")
        if token.strip() and tenant.strip():
            mapping[token.strip()] = tenant.strip()
    return mapping


def known_tokens() -> Dict[str, Principal]:
    tokens: Dict[str, Principal] = {}
    platform = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if platform:
        tokens[platform] = Principal(
            tenant_id=PLATFORM_TENANT,
            token=platform,
            roles=["owner", "platform_officer", "contractor", "customer"],
            is_platform=True,
        )
    for token, tenant in _tenant_tokens().items():
        if token in tokens:
            continue
        tokens[token] = Principal(
            tenant_id=tenant,
            token=token,
            roles=["contractor", "customer"],
        )
    return tokens


def resolve_tenant(authorization: Any) -> Principal:
    token = _header_token(authorization)
    if not token:
        raise TenantError("missing bearer token")
    principal = known_tokens().get(token)
    if principal is None:
        raise TenantError("unknown bearer token")
    return principal


def tenant_of(authorization: Any) -> str:
    return resolve_tenant(authorization).tenant_id


def approved_principals() -> Iterable[str]:
    raw = os.getenv("APPROVED_PRINCIPALS") or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


def require_approved_principal(value: Optional[str]) -> bool:
    """An approval names a principal the platform knows; free text fails."""
    text = str(value or "").strip()
    return bool(text) and text in set(approved_principals())


# -- request tenant context (handlers never take a tenant from a caller) -----
from contextvars import ContextVar

_CURRENT_TENANT: ContextVar[str] = ContextVar("platform_tenant", default="")
_CURRENT_PRINCIPAL: ContextVar[Any] = ContextVar("platform_principal", default=None)


def set_current(principal: Principal) -> Any:
    tenant_token = _CURRENT_TENANT.set(principal.tenant_id)
    principal_token = _CURRENT_PRINCIPAL.set(principal)
    return tenant_token, principal_token


def reset_current(tokens: Any) -> None:
    tenant_token, principal_token = tokens
    _CURRENT_TENANT.reset(tenant_token)
    _CURRENT_PRINCIPAL.reset(principal_token)


def current_tenant() -> str:
    return _CURRENT_TENANT.get()


def current_principal() -> Optional[Principal]:
    return _CURRENT_PRINCIPAL.get()
