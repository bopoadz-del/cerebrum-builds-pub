"""Edge authentication: a platform token, checked on every /v1 route."""

from __future__ import annotations

import hmac
import os
from typing import Optional

from fastapi import HTTPException, Request

from app.tenancy import Principal, bearer_token


def platform_token() -> str:
    value = (os.getenv("PLATFORM_TOKEN") or "").strip()
    if not value:
        raise RuntimeError("PLATFORM_TOKEN must be set at deploy time")
    return value


def _known_tokens() -> list:
    tokens = [platform_token()]
    for item in (os.getenv("TENANT_TOKENS") or "").split(","):
        if ":" in item:
            token = item.split(":", 1)[0].strip()
            if token:
                tokens.append(token)
    return tokens


def authenticate(request: Request) -> Principal:
    supplied = bearer_token(request.headers)
    if not supplied:
        raise HTTPException(status_code=401, detail="missing bearer token")
    for token in _known_tokens():
        if hmac.compare_digest(supplied, token):
            from app.tenancy import resolve_tenant

            return resolve_tenant(request.headers)
    raise HTTPException(status_code=401, detail="invalid bearer token")


def require_auth(request: Request) -> Principal:
    return authenticate(request)
