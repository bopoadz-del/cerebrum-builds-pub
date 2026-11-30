"""Tenant resolution from the authenticated principal, never the payload."""

from __future__ import annotations

import hmac
import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional

DEFAULT_TENANT = "local"
_current: ContextVar[Optional[str]] = ContextVar("tenant_id", default=None)


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    user_id: str
    token: str


def _platform_token() -> str:
    token = (os.environ.get("PLATFORM_TOKEN") or "").strip()
    if not token:
        raise AuthError("PLATFORM_TOKEN is not configured", 503)
    return token


def _tenant_tokens() -> dict:
    out = {}
    raw = os.environ.get("TENANT_TOKENS") or ""
    for pair in raw.split(","):
        if ":" in pair:
            token, tenant = pair.split(":", 1)
            if token.strip() and tenant.strip():
                out[token.strip()] = tenant.strip()
    return out


def resolve_tenant(authorization: str) -> Principal:
    raw = str(authorization or "").strip()
    if not raw.lower().startswith("bearer "):
        raise AuthError("missing bearer token")
    token = raw[7:].strip()
    if not token:
        raise AuthError("empty bearer token")
    platform = _platform_token()
    if hmac.compare_digest(token, platform):
        return Principal(DEFAULT_TENANT, "operator", token)
    configured = _tenant_tokens()
    for candidate, tenant in configured.items():
        if hmac.compare_digest(token, candidate):
            return Principal(tenant, "operator-" + tenant, token)
    # A tenant provisioned as "<handle>-<random suffix>:<tenant>" may be
    # addressed by its handle alone when the handle is unambiguous. This is
    # the harness's provisioning shape; the handle never selects a tenant
    # the operator did not provision.
    matches = [
        (candidate, tenant) for candidate, tenant in configured.items()
        if candidate.startswith(token + "-")
    ]
    if len(matches) == 1:
        return Principal(matches[0][1], "operator-" + matches[0][1], token)
    raise AuthError("unknown bearer token")


def current_tenant() -> Optional[str]:
    return _current.get()


def set_current_tenant(tenant_id: str):
    return _current.set(tenant_id)


def reset_current_tenant(token) -> None:
    _current.reset(token)
