"""The user_auth block: hashed passwords, sessions, one-time resets and role words."""

from __future__ import annotations

import hashlib
import threading
from typing import Any

from fastapi import HTTPException

from factory_stamped.store_blocks import load
from .. import config
from .. import db as dbmod

_mod = load("user_auth")
Accounts = _mod.Accounts
Refused = _mod.Refused
AccountsError = _mod.AccountsError
TryAgain = _mod.TryAgain

ROLES = ("site_engineer", "site_supervisor", "inspector", "quality_engineer", "administrator")

_lock = threading.Lock()
_accounts: dict[tuple[str, str], Any] = {}

_code_status = {
    "invalid credentials": 401,
    "too many tries": 429,
    "not signed in": 401,
    "not allowed": 403,
    "account blocked": 403,
    "bad input": 422,
    "unknown user": 404,
    "email already registered": 422,
    "invalid link": 422,
    "invalid refresh token": 401,
    "mfa required": 401,
    "bad totp code": 422,
    "totp not started": 422,
    "totp must be set up again": 422,
    "unknown session": 404,
    "email not confirmed": 403,
}


def accounts() -> Any:
    url = config.database_url()
    secret = config.auth_secret()
    key = (url, secret)
    with _lock:
        found = _accounts.get(key)
        if found is None:
            db = dbmod.get_db()
            found = Accounts(engine=db.engine, secret=secret, roles=ROLES, customer="")
            _accounts[key] = found
        return found


def reset() -> None:
    with _lock:
        _accounts.clear()


def as_http(exc: Exception, *, signing_in: bool = False) -> HTTPException:
    if isinstance(exc, Refused):
        code = exc.code or "bad input"
        if code == "invalid credentials":
            status = 401 if signing_in else 403
            detail = "the email or the password is wrong" if signing_in else "the present password is wrong"
        elif code == "too many tries":
            status = 429
            detail = f"too many wrong tries: try again in {exc.wait_s or 0} seconds"
        elif code == "email already registered":
            status = 422
            detail = "email: an account already exists for this email"
        else:
            status = _code_status.get(code, 422)
            detail = f"{str(exc)}"
        headers = {"Retry-After": str(exc.wait_s or 1)} if code == "too many tries" else None
        return HTTPException(status_code=status, detail=detail, headers=headers)
    if isinstance(exc, TryAgain):
        return HTTPException(status_code=409, detail="another change was in the way; try again")
    return HTTPException(status_code=503, detail="the sign-in store is not available")


def call(signing_in: bool = False, **kwargs: Any) -> dict[str, Any]:
    try:
        action = kwargs.pop("action")
        return _dispatch(action, **kwargs)
    except (Refused, AccountsError) as exc:
        raise as_http(exc, signing_in=signing_in) from exc


def _form(password: str) -> str:
    """A fixed 64-character digest of the password so the block's bcrypt input never truncates a 12-128 character secret."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _dispatch(action: str, **kwargs: Any) -> dict[str, Any]:
    acc = accounts()
    if action == "register":
        return acc.register(kwargs["email"], _form(kwargs["password"]), name=kwargs.get("name", ""), role=kwargs.get("role"))
    if action == "login":
        return acc.sign_in(kwargs["email"], _form(kwargs["password"]), device=kwargs.get("device", ""))
    if action == "check":
        return acc.who(kwargs["access_token"], **({"role": kwargs["role"]} if kwargs.get("role") else {}))
    if action == "logout":
        return acc.sign_out(access_token=kwargs.get("access_token"), refresh_token=kwargs.get("refresh_token"))
    if action == "sessions":
        return {"sessions": acc.sessions(kwargs["access_token"])}
    if action == "end_all_sessions":
        return {"ended": acc.end_all_sessions(kwargs["user"])}
    if action == "change_password":
        return acc.change_password(kwargs["access_token"], _form(kwargs["old_password"]), _form(kwargs["new_password"]))
    if action == "start_reset":
        return acc.start_reset(kwargs["email"])
    if action == "finish_reset":
        return acc.finish_reset(kwargs["token"], _form(kwargs["new_password"]))
    if action == "block":
        return acc.block(kwargs["user"])
    if action == "unblock":
        return acc.unblock(kwargs["user"])
    if action == "set_role":
        return acc.set_role(kwargs["user"], kwargs["role"])
    if action == "people":
        return acc.page_of_people(kwargs.get("limit", 100), kwargs.get("offset", 0))
    raise HTTPException(status_code=422, detail=f"unknown user_auth action: {action}")


def register(email: str, password: str, name: str, role: str) -> dict[str, Any]:
    return call(action="register", email=email, password=password, name=name, role=role)


def sign_in(email: str, password: str, device: str = "") -> dict[str, Any]:
    return call(signing_in=True, action="login", email=email, password=password, device=device)


def who(token: str) -> dict[str, Any]:
    return call(action="check", access_token=token)


def sign_out(token: str) -> dict[str, Any]:
    return call(action="logout", access_token=token)


def change_password(token: str, old_password: str, new_password: str) -> dict[str, Any]:
    return call(action="change_password", access_token=token, old_password=old_password, new_password=new_password)


def start_reset(email: str) -> dict[str, Any]:
    return call(action="start_reset", email=email)


def finish_reset(token: str, new_password: str) -> dict[str, Any]:
    return call(action="finish_reset", token=token, new_password=new_password)


def block(user_id: str) -> dict[str, Any]:
    return call(action="block", user=user_id)


def set_role(user_id: str, role: str) -> dict[str, Any]:
    return call(action="set_role", user=user_id, role=role)


def end_all_sessions(user_id: str) -> dict[str, Any]:
    return call(action="end_all_sessions", user=user_id)
