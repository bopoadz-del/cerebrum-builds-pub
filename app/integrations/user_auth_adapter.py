"""Adapter over the pulled user_auth block: hashed passwords, one-time sessions, resets and role storage."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from factory_stamped.store_blocks import load

from app.config import policy, settings
from app.core.errors import AppError, conflict, forbidden, not_found, unauthorized, unavailable, unprocessable
from app.integrations import database_adapter

_auth_block = load("user_auth")
Accounts = _auth_block.Accounts
AuthRefused = _auth_block.Refused
AccountsError = _auth_block.AccountsError

_TABLE_LOCK = threading.Lock()
_TABLES_READY: set[str] = set()


def _secret() -> str:
    secret = settings.auth_secret()
    if not secret:
        raise unavailable("AUTH_SECRET is required from the deploy environment; there is no default")
    if len(secret.encode("utf-8")) < 32:
        raise unavailable("AUTH_SECRET must be at least 32 characters")
    return secret


def _database() -> str:
    url = settings.database_url()
    if not url:
        raise unavailable("DATA_DIR or DATABASE_URL is not set")
    return url


def _accounts(customer_id: str) -> Any:
    return Accounts(
        database=_database(),
        secret=_secret(),
        customer=customer_id or "",
        roles=policy.ROLES,
        confirm_first=False,
        access_ttl_s=policy.ACCESS_TOKEN_SECONDS,
        refresh_ttl_s=policy.SESSION_SECONDS,
    )


def ensure_tables() -> None:
    url = _database()
    _secret()
    if url in _TABLES_READY:
        return
    with _TABLE_LOCK:
        if url in _TABLES_READY:
            return
        accounts = _accounts("")
        try:
            accounts.close()
        finally:
            _TABLES_READY.add(url)


def _normal_email(email: str) -> str:
    return unicodedata.normalize("NFC", str(email or "").strip().lower())


def check_password_rule(password: Any, *, field: str = "password") -> str:
    if not isinstance(password, str) or not password.strip():
        raise unprocessable(f"{field} is required", field=field)
    if len(password) < policy.PASSWORD_MIN_LENGTH:
        raise unprocessable(
            f"{field} must be at least {policy.PASSWORD_MIN_LENGTH} characters long",
            field=field,
        )
    if len(password) > policy.PASSWORD_MAX_LENGTH:
        raise unprocessable(
            f"{field} must be at most {policy.PASSWORD_MAX_LENGTH} characters long",
            field=field,
        )
    if any(unicodedata.category(ch) in ("Cc", "Cs") for ch in password):
        raise unprocessable(f"{field} holds a character that cannot be typed again", field=field)
    return password


def _hash_form(password: str) -> str:
    form = unicodedata.normalize("NFKC", password).encode("utf-8")
    return hashlib.sha256(form).hexdigest()


def _prepared(password: str, *, field: str = "password") -> str:
    """Validate the stated rule, then hand user_auth a fixed 64-byte form so bcrypt's 72-byte cut never trims it."""
    check_password_rule(password, field=field)
    return _hash_form(password)


def _map_refusal(exc: Any, *, context: str = "") -> AppError:
    code = getattr(exc, "code", "")
    reason = str(exc)
    wait_s = getattr(exc, "wait_s", None)
    extra = {"wait_s": wait_s} if wait_s else None
    if code in ("invalid credentials", "account blocked", "unknown user"):
        if context == "change_password" and code == "invalid credentials":
            return AppError(422, "The current password is not correct", field="current_password")
        if code == "account blocked":
            return unauthorized("This account is closed")
        return unauthorized("Invalid email or password")
    if code in ("invalid refresh token", "not signed in"):
        return unauthorized(reason or "Sign in is required")
    if code == "email already registered":
        return AppError(422, "That e-mail already has an account", field="email")
    if code == "unknown user":
        return not_found("User not found")
    if code == "not allowed":
        return forbidden(reason)
    if code in ("bad totp code", "mfa required", "totp must be set up again", "totp not started"):
        return unauthorized(reason)
    if code == "email not confirmed":
        return unauthorized(reason)
    if code == "too many tries":
        return AppError(401, reason, extra=extra)
    if code == "invalid link":
        return unprocessable("This reset link is invalid, used or has expired", field="token")
    if code == "unknown session":
        return not_found("Session not found")
    if code == "bad input":
        if "signing secret" in reason.lower() or "AUTH_SECRET" in reason:
            return unavailable(reason)
        if context == "change_password" and "old password" in reason.lower():
            return AppError(422, "The current password is not correct", field="current_password")
        if context == "change_password" and "old one" in reason.lower():
            return AppError(422, "The new password must differ from the current password", field="new_password")
        return AppError(422, reason)
    return unavailable("The sign-in store could not complete the request")


def _call(function, *args, context: str = "", **kwargs):
    try:
        return function(*args, **kwargs)
    except AuthRefused as exc:
        raise _map_refusal(exc, context=context) from exc
    except AccountsError as exc:
        raise unavailable("The sign-in store could not be reached") from exc


def find_people_by_email(email: str) -> list[dict[str, Any]]:
    ensure_tables()
    normalized = _normal_email(email)
    rows = database_adapter.read_rows("auth_people", {"email": normalized})
    return rows


def find_person_by_email(email: str) -> dict[str, Any] | None:
    rows = find_people_by_email(email)
    return rows[0] if rows else None


def person_by_id(user_id: str) -> dict[str, Any] | None:
    if not user_id:
        return None
    ensure_tables()
    rows = database_adapter.read_rows("auth_people", {"id": user_id})
    return rows[0] if rows else None


def register_in_customer(customer_id: str, email: str, password: str, name: str, role: str) -> dict[str, Any]:
    if role not in policy.ROLES:
        raise unprocessable(
            f"role must be one of {', '.join(policy.ROLES)}",
            field="role",
        )
    prepared = _prepared(password)
    accounts = _call(_accounts, customer_id)
    try:
        person = _call(accounts.register, email, prepared, name=name, role=role)
    finally:
        accounts.close()
    return person


def sign_in(email: str, password: str) -> dict[str, Any]:
    normalized = _normal_email(email)
    if not isinstance(password, str) or not password:
        raise unauthorized("Invalid email or password")
    prepared = _hash_form(password)
    person = find_person_by_email(normalized)
    if person is None:
        raise unauthorized("Invalid email or password")
    customer_id = person["customer"]
    accounts = _call(_accounts, customer_id)
    try:
        pair = _call(accounts.sign_in, normalized, prepared)
        who = _call(accounts.who, pair["access_token"])
    finally:
        accounts.close()
    session_expires_at = datetime.now(UTC) + timedelta(seconds=policy.SESSION_SECONDS)
    return {
        **pair,
        "user_id": who["id"],
        "customer_id": customer_id,
        "role": who["role"],
        "email": who["email"],
        "name": who["name"],
        "session_expires_at": session_expires_at,
    }


def _decode_unverified(token: str) -> dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        payload = parts[1]
        padding = "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload + padding))
    except Exception:  # noqa: BLE001 - malformed tokens are simply not signed in
        return {}


def _customer_of_refresh_token(refresh_token: str) -> str | None:
    ensure_tables()
    digest = hashlib.sha256(str(refresh_token).encode("utf-8", "surrogatepass")).hexdigest()
    rows = database_adapter.read_rows("auth_refresh", {"digest": digest})
    if not rows:
        return None
    sessions = database_adapter.read_rows("auth_sessions", {"id": rows[0]["session"]})
    if not sessions:
        return None
    people = database_adapter.read_rows("auth_people", {"id": sessions[0]["person"]})
    return people[0]["customer"] if people else None


def refresh(refresh_token: str) -> dict[str, Any]:
    customer_id = _customer_of_refresh_token(refresh_token)
    if not customer_id:
        raise unauthorized("This refresh token was used before or has ended; sign in again")
    accounts = _call(_accounts, customer_id)
    try:
        pair = _call(accounts.refresh, refresh_token)
    finally:
        accounts.close()
    session_expires_at = datetime.now(UTC) + timedelta(seconds=policy.SESSION_SECONDS)
    return {**pair, "session_expires_at": session_expires_at}


def who(access_token: str) -> dict[str, Any]:
    if not access_token:
        raise unauthorized("Sign in is required")
    payload = _decode_unverified(access_token)
    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise unauthorized("The access token is missing, wrong or has ended")
    person = person_by_id(user_id)
    if person is None:
        raise unauthorized("The access token is missing, wrong or has ended")
    customer_id = person["customer"]
    accounts = _call(_accounts, customer_id)
    try:
        found = _call(accounts.who, access_token)
    finally:
        accounts.close()
    return {**found, "customer_id": customer_id, "access_token": access_token}


def logout(access_token: str) -> bool:
    me = who(access_token)
    accounts = _call(_accounts, me["customer_id"])
    try:
        result = _call(accounts.sign_out, access_token=access_token)
    finally:
        accounts.close()
    return bool(result.get("ended"))


def change_password(access_token: str, current_password: str, new_password: str) -> dict[str, Any]:
    check_password_rule(new_password, field="new_password")
    me = who(access_token)
    old_prepared = _prepared(current_password, field="current_password")
    new_prepared = _prepared(new_password, field="new_password")
    accounts = _call(_accounts, me["customer_id"])
    try:
        result = _call(
            accounts.change_password,
            access_token,
            old_prepared,
            new_prepared,
            context="change_password",
        )
    finally:
        accounts.close()
    return {
        "changed": bool(result.get("changed", True)),
        "other_sessions_ended": int(result.get("ended") or 0) > 0,
        "ended_count": int(result.get("ended") or 0),
    }


def start_reset(email: str) -> dict[str, Any]:
    normalized = _normal_email(email)
    person = find_person_by_email(normalized)
    if person is None or bool(person.get("blocked")):
        return {"email": normalized, "token": None, "exists": False}
    accounts = _call(_accounts, person["customer"])
    try:
        result = _call(accounts.start_reset, normalized)
    finally:
        accounts.close()
    return {**result, "exists": bool(result.get("token")), "user_id": person["id"], "customer_id": person["customer"]}


def _customer_of_reset_token(token: str) -> str | None:
    ensure_tables()
    digest = hashlib.sha256(str(token).encode("utf-8", "surrogatepass")).hexdigest()
    rows = database_adapter.read_rows("auth_links", {"digest": digest})
    if not rows:
        return None
    link = next((row for row in rows if row.get("purpose") == "reset"), None)
    if link is None:
        return None
    people = database_adapter.read_rows("auth_people", {"id": link["person"]})
    return people[0]["customer"] if people else None


def finish_reset(token: str, new_password: str) -> bool:
    check_password_rule(new_password, field="new_password")
    if not isinstance(token, str) or not token.strip():
        raise unprocessable("token is required", field="token")
    customer_id = _customer_of_reset_token(token)
    if not customer_id:
        raise unprocessable("This reset link is invalid, used or has expired", field="token")
    prepared = _prepared(new_password, field="new_password")
    accounts = _call(_accounts, customer_id)
    try:
        _call(accounts.finish_reset, token, prepared)
    finally:
        accounts.close()
    return True


def set_role(user_id: str, role: str, customer_id: str) -> dict[str, Any]:
    if role not in policy.ROLES:
        raise unprocessable(f"role must be one of {', '.join(policy.ROLES)}", field="role")
    accounts = _call(_accounts, customer_id)
    try:
        result = _call(accounts.set_role, user_id, role)
    finally:
        accounts.close()
    return result


def block_account(user_id: str, customer_id: str) -> dict[str, Any]:
    accounts = _call(_accounts, customer_id)
    try:
        result = _call(accounts.block, user_id)
    finally:
        accounts.close()
    return result


def list_people(customer_id: str, limit: int, offset: int) -> dict[str, Any]:
    accounts = _call(_accounts, customer_id)
    try:
        result = _call(accounts.page_of_people, limit, offset)
    finally:
        accounts.close()
    return result
