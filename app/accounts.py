"""Adapter over the user_auth Store block.

States the password minimum 10 characters and maximum 128, refuses too short
and too long in identical words, never returns a reset token and never ships
a fixed secret (AUTH_SECRET comes from the deploy environment only).
"""

from __future__ import annotations

import hashlib
import threading

from factory_stamped.store_blocks import load

from app import config

MIN_PASSWORD = 10
MAX_PASSWORD = 128
PASSWORD_WORDS = "The password must be between 10 and 128 characters long."

_LOCK = threading.Lock()
_ACCOUNTS: dict[tuple[str, str], object] = {}


class PasswordLengthError(ValueError):
    def __init__(self) -> None:
        super().__init__(PASSWORD_WORDS)


class AuthRefused(Exception):
    def __init__(self, reason: str, code: str = "", wait_s: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code
        self.wait_s = wait_s


def _module():
    return load("user_auth")


def _accounts():
    try:
        secret = config.auth_secret()
    except config.ConfigMissing as exc:
        raise AuthRefused(f"{exc.name} is not set", code="config") from exc
    url = config.database_url()
    key = (url, secret)
    with _LOCK:
        found = _ACCOUNTS.get(key)
        if found is None:
            mod = _module()
            found = mod.Accounts(url, secret, roles=("counter", "workshop", "manager", "admin"))
            _ACCOUNTS[key] = found
        return found


def reset_cache() -> None:
    with _LOCK:
        _ACCOUNTS.clear()


def check_password_bounds(password) -> str:
    """The password as text within the stated bounds, refused in the same words either way."""
    if not isinstance(password, str):
        raise PasswordLengthError()
    if len(password) < MIN_PASSWORD or len(password) > MAX_PASSWORD:
        raise PasswordLengthError()
    return password


def _for_block(password: str) -> str:
    """bcrypt only takes 72 bytes; a longer stated password is pre-hashed so 128 works."""
    if len(password.encode("utf-8")) > 72:
        return hashlib.sha256(password.encode("utf-8")).hexdigest()
    return password


def _translate(exc: Exception) -> AuthRefused:
    if isinstance(exc, AuthRefused):
        return exc
    code = getattr(exc, "code", "") or ""
    wait_s = getattr(exc, "wait_s", None)
    return AuthRefused(str(exc), code=code, wait_s=wait_s)


def _call(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - block refusal or its error
        if exc.__class__.__name__ == "Refused":
            raise _translate(exc) from exc
        if exc.__class__.__name__ in ("AccountsError", "TryAgain"):
            raise AuthRefused(str(exc), code="error") from exc
        raise


def register(email: str, password: str, name: str = "", role: str = "counter") -> dict:
    clean = check_password_bounds(password)
    mod = _module()
    return _call(lambda: _accounts().register(email, _for_block(clean), name=name, role=role))


def sign_in(email: str, password: str) -> dict:
    mod = _module()
    if not isinstance(password, str) or not password:
        raise AuthRefused("invalid credentials", code="invalid credentials")
    return _call(lambda: _accounts().sign_in(email, _for_block(password)))


def check(access_token: str) -> dict:
    return _call(lambda: _accounts().who(access_token))


def sign_out(access_token: str) -> dict:
    return _call(lambda: _accounts().sign_out(access_token=access_token))


def change_password(access_token: str, old_password: str, new_password: str) -> dict:
    new_clean = check_password_bounds(new_password)
    if not isinstance(old_password, str) or not old_password:
        raise AuthRefused("the present password is required", code="invalid credentials")
    return _call(
        lambda: _accounts().change_password(access_token, _for_block(old_password), _for_block(new_clean))
    )


def start_reset(email: str) -> dict:
    """A reset token for the address's open account, or None; never returned to a caller."""
    try:
        return _call(lambda: _accounts().start_reset(email))
    except AuthRefused as exc:
        if exc.code == "bad input":
            return {"email": email, "token": None}
        raise


def finish_reset(token: str, new_password: str) -> dict:
    clean = check_password_bounds(new_password)
    return _call(lambda: _accounts().finish_reset(token, _for_block(clean)))


def block(user_id: str) -> dict:
    return _call(lambda: _accounts().block(user_id))


def unblock(user_id: str) -> dict:
    return _call(lambda: _accounts().unblock(user_id))


def set_role(user_id: str, role: str) -> dict:
    return _call(lambda: _accounts().set_role(user_id, role))


def refresh(refresh_token: str) -> dict:
    return _call(lambda: _accounts().refresh(refresh_token))
