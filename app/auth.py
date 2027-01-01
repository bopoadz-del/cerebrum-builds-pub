"""Adapter around the user_auth block: hashed passwords, tokens, sessions, resets. AUTH_SECRET from the environment."""

from __future__ import annotations

import threading

from factory_stamped.store_blocks import load

from . import settings
from .errors import AppError, Conflict, Forbidden, Invalid, NotFound, NotSignedIn

_block = load("user_auth")
Accounts = _block.Accounts
BlockRefused = _block.Refused
TryAgain = _block.TryAgain
AccountsError = _block.AccountsError

ROLES = ("counter", "workshop", "manager")
MIN_PASSWORD = 10
MAX_PASSWORD = 128

_lock = threading.RLock()
_instance: dict = {}

_STATUS = {
    "not signed in": 401,
    "invalid credentials": 401,
    "invalid refresh token": 401,
    "invalid link": 400,
    "unknown session": 404,
    "not allowed": 403,
    "account blocked": 403,
    "too many tries": 429,
    "email already registered": 409,
    "unknown user": 404,
    "totp must be set up again": 401,
    "mfa required": 401,
    "bad totp code": 401,
    "totp not started": 409,
    "email not confirmed": 401,
    "bad input": 422,
}


def accounts() -> "Accounts":
    """The product's one sign-in store: people of the whole installation, kept apart per shop by membership."""
    path, secret = settings.database_file(), settings.auth_secret()
    with _lock:
        made = _instance.get("accounts")
        if made is not None and _instance.get("key") == (path, secret):
            return made
        made = Accounts(path, secret, customer="", roles=ROLES)
        _instance["accounts"] = made
        _instance["key"] = (path, secret)
        return made


def reset() -> None:
    with _lock:
        made = _instance.pop("accounts", None)
        _instance.pop("key", None)
    if made is not None:
        try:
            made.close()
        except Exception:  # noqa: BLE001
            pass


def translated(exc: "BlockRefused") -> AppError:
    status = _STATUS.get(getattr(exc, "code", ""), 400)
    error = AppError(str(exc) or "refused", status=status)
    wait = getattr(exc, "wait_s", None)
    if wait:
        error.wait_s = wait  # type: ignore[attr-defined]
    return error


def check_password_form(password: object, field: str = "password") -> str:
    if not isinstance(password, str):
        raise Invalid(f"{field} is required, {MIN_PASSWORD} to {MAX_PASSWORD} characters", field=field)
    length = len(password)
    if length < MIN_PASSWORD:
        raise Invalid(f"{field} is too short: at least {MIN_PASSWORD} characters are needed", field=field)
    if length > MAX_PASSWORD:
        raise Invalid(f"{field} is too long: at most {MAX_PASSWORD} characters are allowed", field=field)
    if not password.strip():
        raise Invalid(f"{field} is blank", field=field)
    return password


def register(email: str, password: str, name: str, role: str) -> dict:
    check_password_form(password)
    try:
        return accounts().register(email, password, name=name, role=role)
    except BlockRefused as exc:
        raise translated(exc) from None
    except TryAgain:
        raise Conflict("another change was in the way: try again") from None


def sign_in(email: str, password: str, device: str = "") -> dict:
    if not isinstance(password, str) or not password:
        raise Invalid("password is required", field="password")
    try:
        return accounts().sign_in(email, password, device=device)
    except BlockRefused as exc:
        raise translated(exc) from None
    except TryAgain:
        raise Conflict("another change was in the way: try again") from None


def who(token: str) -> dict:
    try:
        return accounts().who(token)
    except BlockRefused as exc:
        raise translated(exc) from None


def refresh(refresh_token: str) -> dict:
    try:
        return accounts().refresh(refresh_token)
    except BlockRefused as exc:
        raise translated(exc) from None


def sign_out(access_token: str | None, refresh_token: str | None = None) -> dict:
    try:
        return accounts().sign_out(access_token, refresh_token)
    except BlockRefused as exc:
        raise translated(exc) from None


def end_all_sessions(user_id: str) -> dict:
    return accounts().end_all_sessions(user_id)


def change_password(access_token: str, old_password: str, new_password: str) -> dict:
    check_password_form(new_password, "new_password")
    if not isinstance(old_password, str) or not old_password:
        raise Invalid("old_password is required", field="old_password")
    try:
        return accounts().change_password(access_token, old_password, new_password)
    except BlockRefused as exc:
        raise translated(exc) from None


def start_reset(email: str) -> str | None:
    try:
        return accounts().start_reset(email).get("token")
    except BlockRefused as exc:
        raise translated(exc) from None


def finish_reset(token: str, new_password: str) -> dict:
    check_password_form(new_password, "new_password")
    try:
        return accounts().finish_reset(token, new_password)
    except BlockRefused as exc:
        raise translated(exc) from None


def person(user_id: str) -> dict:
    try:
        return accounts().person(user_id)
    except BlockRefused as exc:
        raise translated(exc) from None


def find_person(email: str) -> dict | None:
    try:
        return accounts().person(email)
    except BlockRefused:
        return None


def set_role(user_id: str, role: str) -> None:
    try:
        accounts().set_role(user_id, role)
    except BlockRefused as exc:
        raise translated(exc) from None


def block(user_id: str) -> None:
    try:
        accounts().block(user_id)
    except BlockRefused as exc:
        raise translated(exc) from None
