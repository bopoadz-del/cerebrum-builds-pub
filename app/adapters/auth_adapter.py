"""Adapter over the vendored user_auth block (kaccounts).

Handles hashed passwords, access and refresh tokens, sign-out, password
changes that end other sessions, one-time reset links and account blocking.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any

from app import config
from app.errors import ApiError
from app.roles import ROLES

_VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "blocks" / "user_auth"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

from kaccounts import Accounts, AccountsError, Refused, TryAgain  # noqa: E402
from app.adapters import database_adapter as db  # noqa: E402

_LOCK = threading.RLock()
_ACCOUNTS: Accounts | None = None
_ACCOUNTS_KEY: tuple[str, str] | None = None


def _accounts() -> Accounts:
    global _ACCOUNTS, _ACCOUNTS_KEY
    secret = config.auth_secret()
    if not secret:
        raise ApiError(503, "AUTH_SECRET is not set", field="AUTH_SECRET")
    if len(secret.encode("utf-8")) < 32:
        raise ApiError(503, "AUTH_SECRET must be 32 random characters or more", field="AUTH_SECRET")
    engine = db.get_engine()
    db.ensure_schema(engine)
    key = (db.engine_key(engine), secret)
    with _LOCK:
        if _ACCOUNTS is not None and _ACCOUNTS_KEY == key:
            return _ACCOUNTS
        try:
            _ACCOUNTS = Accounts(engine=engine, secret=secret, roles=tuple(ROLES))
            _ACCOUNTS_KEY = key
            return _ACCOUNTS
        except Refused as exc:
            raise ApiError(503, str(exc), field="AUTH_SECRET") from exc
        except AccountsError as exc:
            raise ApiError(503, f"the account store is not available: {exc}") from exc


def reset_cache() -> None:
    global _ACCOUNTS, _ACCOUNTS_KEY
    with _LOCK:
        _ACCOUNTS = None
        _ACCOUNTS_KEY = None


def _refused(exc: Refused, *, field: str | None = None, default_status: int = 400) -> ApiError:
    code = getattr(exc, "code", "")
    reason = str(exc)
    if code == "invalid credentials":
        return ApiError(401, reason)
    if code == "account blocked":
        return ApiError(403, reason)
    if code == "too many tries":
        status = 429
    elif code in ("not signed in", "invalid refresh token"):
        status = 401
    elif code == "not allowed":
        status = 403
    elif code == "email already registered":
        status = 409
        field = field or "email"
    elif code == "bad input":
        status = 422
    else:
        status = default_status
    extra = {}
    wait_s = getattr(exc, "wait_s", None)
    if wait_s:
        extra["wait_seconds"] = wait_s
    return ApiError(status, reason, field=field, extra=extra)


def register(email: str, password: str, name: str, role: str, *, password_field: str = "password") -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.register(email, password, name=name, role=role)
    except Refused as exc:
        fld = password_field if getattr(exc, "code", "") == "bad input" and "password" in str(exc).lower() else "email"
        raise _refused(exc, field=fld) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def sign_in(email: str, password: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        pair = accounts.sign_in(email, password)
        person = accounts.who(pair["access_token"])
        return {**pair, "user": person}
    except Refused as exc:
        raise _refused(exc, field="email" if "email" in str(exc).lower() else None) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def who(token: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.who(token)
    except Refused as exc:
        raise _refused(exc) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def sign_out(token: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.sign_out(access_token=token)
    except Refused as exc:
        raise _refused(exc) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def change_password(token: str, old_password: str, new_password: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.change_password(token, old_password, new_password)
    except Refused as exc:
        message = str(exc).lower()
        if getattr(exc, "code", "") == "invalid credentials" or "old password" in message:
            field = "old_password"
        elif "password" in message:
            field = "new_password"
        else:
            field = None
        raise _refused(exc, field=field) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def start_reset(email: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.start_reset(email)
    except Refused as exc:
        raise _refused(exc, field="email") from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def finish_reset(token: str, new_password: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.finish_reset(token, new_password)
    except Refused as exc:
        raise _refused(exc, field="new_password" if "password" in str(exc).lower() else "token") from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def block(user_id: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.block(user_id)
    except Refused as exc:
        raise _refused(exc) from exc
    except (AccountsError, TryAgain) as exc:
        raise ApiError(503, f"the account store is not available: {exc}") from exc


def set_role(user_id: str, role: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.set_role(user_id, role)
    except Refused as exc:
        raise _refused(exc) from exc


def person(user_id: str) -> dict[str, Any]:
    accounts = _accounts()
    try:
        return accounts.person(user_id)
    except Refused as exc:
        raise _refused(exc) from exc
