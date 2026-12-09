"""Request-edge security helpers.

Authn is the bearer token resolved by ``app.tenancy``; this module holds the
shared checks around it: a required-principal dependency and a guard that
refuses egress to private addresses when a caller controls a URL.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import Header, HTTPException

from app.tenancy import AuthError, resolve_tenant


def require_principal(authorization: str = Header(default="")) -> str:
    try:
        return resolve_tenant({"authorization": authorization}).tenant_id
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc))


def _private(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.gethostbyname(host))
        except (OSError, ValueError):
            return True
    return address.is_private or address.is_loopback or address.is_link_local or address.is_reserved


def assert_public_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("only http(s) URLs with a host are allowed")
    if _private(parsed.hostname):
        raise ValueError("egress to a private address is refused")
    return url
