"""Authentication and tenant resolution from the deploy environment only.

No token literal and no environment fallback token ships in this module.
``PLATFORM_TOKEN`` authenticates the platform tenant; ``TENANT_TOKENS``
carries ``token:tenant`` pairs for further tenants.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

PLATFORM_TENANT = "local"


class AuthenticationError(RuntimeError):
    """No authenticated principal for the request."""


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    token: str
    role: str = "operator"


def _header(headers: Any, name: str) -> Optional[str]:
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except AttributeError:
        value = None
    if value is None and hasattr(headers, "items"):
        for key, candidate in headers.items():
            if str(key).lower() == name.lower():
                value = candidate
                break
    return str(value) if value else None


def bearer_token(headers: Any) -> Optional[str]:
    raw = _header(headers, "authorization")
    if not raw:
        return None
    scheme, _, value = raw.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def _tenant_tokens() -> Dict[str, str]:
    raw = os.getenv("TENANT_TOKENS") or ""
    out: Dict[str, str] = {}
    for entry in raw.split(","):
        token, _, tenant = entry.strip().partition(":")
        if token and tenant:
            out[token.strip()] = tenant.strip()
    return out


def token_table() -> Dict[str, str]:
    table: Dict[str, str] = {}
    platform = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if platform:
        table[platform] = PLATFORM_TENANT
    table.update(_tenant_tokens())
    return table


def tenant_for_token(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    table = token_table()
    for known, tenant in table.items():
        if hmac.compare_digest(str(known), str(token)):
            return tenant
    return None
