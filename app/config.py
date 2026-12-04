"""Runtime settings, read from the environment (never baked into the image).

A missing value that the platform cannot run without is a named error at the
moment it is used, so a deploy failure says which variable is absent.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


class ConfigError(RuntimeError):
    """A required environment setting is absent."""


def env(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def required(name: str) -> str:
    value = env(name)
    if value is None:
        raise ConfigError("%s is not set; the operator must provide it" % name)
    return value


def storage_path() -> Path:
    return Path(env("STORAGE_PATH", "./data") or "./data")


def platform_token() -> Optional[str]:
    """The platform tenant's bearer token. There is no baked fallback."""
    return env("PLATFORM_TOKEN")


def tenant_tokens() -> dict:
    """TENANT_TOKENS is ``token:tenant`` pairs, comma separated."""
    out = {}
    raw = env("TENANT_TOKENS", "") or ""
    for pair in raw.split(","):
        token, _, tenant = pair.partition(":")
        token = token.strip()
        tenant = tenant.strip()
        if token and tenant:
            out[token] = tenant
    return out


def local_drive_root() -> Path:
    """Keep local_drive inside the mounted disk when the operator sets one."""
    configured = env("LOCAL_DRIVE_ROOT")
    if configured:
        return Path(configured)
    return storage_path()
