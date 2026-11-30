"""Tenant resolution from the authenticated principal.

One tenant per request. The token map is deployment configuration:
PLATFORM_TOKEN is the platform tenant; TENANT_TOKENS holds further
"token:tenant" pairs. Nothing is baked into the image.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

DEFAULT_TENANT = "local"
PLATFORM_TENANT = "local"


class Unauthenticated(Exception):
    """The request carries no principal the platform knows."""


@dataclass(frozen=True)
class Tenant:
    tenant_id: str
    token: str


def _token_map() -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    platform_token = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if platform_token:
        mapping[platform_token] = PLATFORM_TENANT
    for pair in (os.getenv("TENANT_TOKENS") or "").split(","):
        token, _, tenant = pair.partition(":")
        token = token.strip()
        tenant = tenant.strip()
        if token and tenant:
            mapping[token] = tenant
    return mapping


def bearer_from(authorization: Any) -> Optional[str]:
    if authorization is None:
        return None
    if isinstance(authorization, dict):
        for key, value in authorization.items():
            if str(key).lower() == "authorization":
                authorization = value
                break
        else:
            return None
    text = str(authorization).strip()
    scheme, _, token = text.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def resolve_tenant(authorization: Any) -> Tenant:
    token = bearer_from(authorization)
    if not token:
        raise Unauthenticated("missing bearer token")
    tenant_id = _token_map().get(token)
    if not tenant_id:
        raise Unauthenticated("unknown bearer token")
    return Tenant(tenant_id=tenant_id, token=token)
