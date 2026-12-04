"""Tenant resolution from the authenticated principal.

One tenant per request, always. The tenant is never taken from the payload:
it is resolved from the bearer token the caller presented. An unknown token
is not a tenant -- it is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app import config

DEFAULT_TENANT = "local"


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    token: str
    source: str = "platform"


class TenancyError(PermissionError):
    """No tenant could be resolved for the presented credential."""


def resolve_tenant(authorization: Optional[str] = None) -> Principal:
    header = (authorization or "").strip()
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise TenancyError("missing bearer token")
    token = token.strip()

    platform = config.platform_token()
    if platform and token == platform:
        return Principal(tenant_id=DEFAULT_TENANT, token=token)

    mapped = config.tenant_tokens().get(token)
    if mapped:
        return Principal(tenant_id=mapped, token=token)
    raise TenancyError("unknown bearer token")


def tenant_id_of(authorization: Optional[str] = None) -> str:
    return resolve_tenant(authorization).tenant_id
