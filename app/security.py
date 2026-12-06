"""Bearer-token authentication.

Tokens come from the deploy environment only -- ``PLATFORM_TOKEN`` for the
platform tenant and ``TENANT_TOKENS`` (comma-separated ``token:tenant``) for
further tenants. There is no baked literal and no environment fallback token;
an unset environment refuses every request.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from typing import Optional


class AuthenticationError(ValueError):
    """No valid principal for this request."""


@dataclass(frozen=True)
class Principal:
    user_id: str
    tenant_id: str
    kind: str


def _token_pairs() -> dict:
    pairs = {}
    platform = os.getenv("PLATFORM_TOKEN")
    if platform:
        pairs[platform] = ("platform", "local")
    for item in (os.getenv("TENANT_TOKENS") or "").split(","):
        token, _, tenant = item.partition(":")
        token, tenant = token.strip(), tenant.strip()
        if token and tenant:
            pairs[token] = ("tenant", tenant)
    return pairs


def authenticate(authorization: Optional[str]) -> Principal:
    if not authorization or not authorization.strip():
        raise AuthenticationError("missing bearer token")
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("authorization must be a bearer token")
    token = token.strip()
    for candidate, (kind, tenant) in _token_pairs().items():
        if hmac.compare_digest(token, candidate):
            return Principal(user_id=tenant, tenant_id=tenant, kind=kind)
    raise AuthenticationError("invalid bearer token")
