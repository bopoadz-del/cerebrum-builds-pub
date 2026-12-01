"""Tenant resolution from the authenticated principal only.

A tenant never comes from the request payload. The platform token names the
platform tenant; TENANT_TOKENS carries further ``token:tenant`` pairs.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

PLATFORM_TENANT = "platform"


class Unauthorized(RuntimeError):
    pass


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    role: str = "contracts_manager"
    token: str = ""


def _tokens() -> Dict[str, str]:
    pairs: Dict[str, str] = {}
    platform = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if platform:
        pairs[platform] = PLATFORM_TENANT
    raw = (os.getenv("TENANT_TOKENS") or "").strip()
    for entry in raw.split(","):
        if ":" not in entry:
            continue
        token, _, tenant = entry.partition(":")
        token, tenant = token.strip(), tenant.strip()
        if token and tenant:
            pairs[token] = tenant
    return pairs


def bearer_token(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        raw = value.get("Authorization") or value.get("authorization") or ""
    else:
        raw = value or ""
    text = str(raw).strip()
    if not text:
        return None
    if text.lower().startswith("bearer "):
        return text[7:].strip()
    return text


def resolve_tenant(auth: Any) -> Optional[Principal]:
    token = bearer_token(auth)
    if not token:
        return None
    for candidate, tenant in _tokens().items():
        if hmac.compare_digest(candidate, token):
            return Principal(tenant_id=tenant, token=token)
    return None


def require_tenant(auth: Any) -> Principal:
    principal = resolve_tenant(auth)
    if principal is None:
        raise Unauthorized("a valid platform bearer token is required")
    return principal
