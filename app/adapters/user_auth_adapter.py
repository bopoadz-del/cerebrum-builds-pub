"""user_auth adapter: bcrypt password hashing and HANDY_SECRET_KEY-signed tokens.

The Store block's bcrypt hashing and access-token issue/validation are applied
to Handy's stored users; the signing key comes only from the deploy environment
(HANDY_SECRET_KEY), never from a value written in this code.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

import bcrypt

from .. import config

TOKEN_TTL_SECONDS = 24 * 60 * 60


class TokenError(ValueError):
    """The bearer token is missing, malformed, tampered with or expired."""


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def issue_access_token(user_id: str, secret: str | None = None) -> str:
    key = secret if secret is not None else config.secret_key_or_error()
    if not key:
        raise config.ConfigError("HANDY_SECRET_KEY", "HANDY_SECRET_KEY is not set")
    now = int(time.time())
    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
        "jti": uuid.uuid4().hex,
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64e(signature)}"


def verify_access_token(token: str, secret: str | None = None) -> str:
    if not token or "." not in token:
        raise TokenError("malformed token")
    key = secret if secret is not None else config.secret_key_or_error()
    if not key:
        raise config.ConfigError("HANDY_SECRET_KEY", "HANDY_SECRET_KEY is not set")
    body, sig = token.rsplit(".", 1)
    try:
        expected = hmac.new(key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        provided = _b64d(sig)
    except (ValueError, UnicodeEncodeError):
        raise TokenError("malformed token")
    if not hmac.compare_digest(expected, provided):
        raise TokenError("token signature is invalid")
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise TokenError("malformed token payload")
    if not isinstance(payload, dict) or not payload.get("sub"):
        raise TokenError("malformed token payload")
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise TokenError("token has expired")
    return str(payload["sub"])


# The block's run() entry point (inputs declared: none; token and hashing are
# exercised directly by the product's security layer).
def hash_or_verify(action: str, **kwargs):
    if action == "hash":
        return {"password_hash": hash_password(kwargs["password"])}
    if action == "verify":
        return {"valid": verify_password(kwargs.get("password", ""), kwargs.get("password_hash", ""))}
    if action == "issue":
        return {"access_token": issue_access_token(kwargs["user_id"], kwargs.get("secret"))}
    if action == "verify_token":
        return {"user_id": verify_access_token(kwargs["token"], kwargs.get("secret"))}
    raise ValueError(f"unknown user_auth action: {action}")
