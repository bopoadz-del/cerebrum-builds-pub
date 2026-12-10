"""Tenant resolution from the authenticated principal.

One tenant per request.  A tenant token map comes from TENANT_TOKENS
("token:tenant,...") so a second tenant can exist without baking a token
into code; every other valid platform token resolves to the default tenant.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

DEFAULT_TENANT = "local"


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    organisation_id: str
    token: str
    roles: tuple = ("site_supervisor", "project_manager")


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
    except Exception:  # noqa: BLE001
        return ""


def bearer_token(headers: Any) -> str:
    raw = _header(headers, "authorization").strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return raw


def _tenant_map() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for item in (os.getenv("TENANT_TOKENS") or "").split(","):
        if ":" in item:
            token, tenant = item.split(":", 1)
            if token.strip():
                out[token.strip()] = tenant.strip() or DEFAULT_TENANT
    return out


def resolve_tenant(headers: Any) -> Principal:
    token = bearer_token(headers)
    tenant = _tenant_map().get(token, DEFAULT_TENANT)
    return Principal(tenant_id=tenant, organisation_id=tenant, token=token)


def tenant_of(headers: Any) -> str:
    return resolve_tenant(headers).tenant_id
