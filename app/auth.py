"""Adapter to the user_auth block: registration, sign-in, sessions, passwords and TOTP."""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import Request
from factory_stamped.store_blocks import load

from .config import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, get_settings
from .errors import AppError, forbidden, not_found, unauthorized, unprocessable
from .store import store

_mod = load("user_auth")
Accounts = _mod.Accounts
AccountsRefused = _mod.Refused
AccountsError = _mod.AccountsError
TryAgain = _mod.TryAgain

_lock = threading.Lock()
_accounts: Optional[Accounts] = None


def accounts() -> Accounts:
    global _accounts
    with _lock:
        if _accounts is None:
            s = get_settings()
            st = store()
            if st.db is None:
                raise AppError(503, "database is not available")
            _accounts = Accounts(engine=st.db.engine, secret=s.auth_secret, customer="", roles=("user", "admin"))
        return _accounts


def reset_auth() -> None:
    global _accounts
    with _lock:
        if _accounts is not None:
            try:
                _accounts.close()
            except Exception:
                pass
        _accounts = None


def validate_password(password: Any, field: str = "password", email: str = "") -> str:
    """State policy: 12 to 128 characters; too long refused in words like too short."""
    if not isinstance(password, str) or not password.strip():
        raise unprocessable(f"{field} is required", field)
    if len(password) < PASSWORD_MIN_LENGTH:
        raise unprocessable(f"the password needs {PASSWORD_MIN_LENGTH} characters or more", field)
    if len(password) > PASSWORD_MAX_LENGTH:
        raise unprocessable(f"the password is too long: {PASSWORD_MAX_LENGTH} characters at most", field)
    if any(ord(c) < 32 or ord(c) == 127 for c in password):
        raise unprocessable("the password holds a control character that cannot be typed again", field)
    if email and password.strip().lower() == email.strip().lower():
        raise unprocessable("the password must not be the email", field)
    return password


def prepare_password(password: str) -> str:
    """Keep bcrypt's 72-byte limit from shortening a valid long password: hash long ones deterministically."""
    raw = password.encode("utf-8", "surrogatepass")
    if len(raw) <= 72:
        return password
    return "pw:" + hashlib.sha256(raw).hexdigest()


def _map_refusal(exc: Exception) -> AppError:
    code = getattr(exc, "code", None)
    reason = str(exc)
    wait = getattr(exc, "wait_s", None)
    if code in ("not signed in", "invalid refresh token", "invalid credentials", "mfa required", "bad totp code", "totp must be set up again"):
        if wait:
            return AppError(429, f"{reason} (wait {wait} seconds)")
        return AppError(401, reason)
    if code in ("not allowed", "account blocked", "email not confirmed"):
        return forbidden(reason)
    if code in ("email already registered",):
        return AppError(409, reason)
    if code in ("too many tries",):
        return AppError(429, reason)
    if code in ("bad input", "invalid link", "totp not started", "unknown session"):
        return AppError(422, reason)
    if code == "unknown user":
        return not_found("account")
    return AppError(400, reason)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except AccountsRefused as exc:
        raise _map_refusal(exc) from exc
    except TryAgain:
        return _call(fn, *args, **kwargs)
    except AccountsError as exc:
        raise AppError(503, f"the account store could not be used: {exc}") from exc


@dataclass
class Identity:
    user_id: str
    email: str
    name: str
    role: str
    confirmed: bool
    session: str
    access_token: str
    customer_id: Optional[str]
    membership_role: Optional[str]

    @property
    def is_admin(self) -> bool:
        return self.membership_role == "admin"


def membership_of(user_id: str, customer_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    rows = store().read("memberships", {"user_id": user_id}, order="created_at", limit=50)
    for row in rows:
        if row.get("blocked"):
            continue
        if customer_id is None or row.get("customer_id") == customer_id:
            return row
    return None


def effective_role(identity: Identity) -> str:
    if identity.is_admin:
        return "admin"
    if store().count("project_roles", {"user_id": identity.user_id, "project_role": "admin"}) > 0:
        return "admin"
    return "user"


def get_identity(request: Request) -> Identity:
    header = request.headers.get("Authorization") or ""
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise unauthorized()
    token = parts[1].strip()
    row = _call(accounts().who, token)
    membership = membership_of(row["id"])
    return Identity(
        user_id=row["id"], email=row["email"], name=row.get("name") or "", role=row.get("role") or "user",
        confirmed=bool(row.get("confirmed")), session=row.get("session") or "", access_token=token,
        customer_id=membership.get("customer_id") if membership else None,
        membership_role=membership.get("role") if membership else None,
    )


def require_customer(identity: Identity) -> str:
    if not identity.customer_id:
        raise forbidden("no organisation is set up for this account yet")
    return identity.customer_id


def person_public(user_id: str) -> Optional[dict[str, Any]]:
    try:
        return accounts().person(user_id)
    except Exception:
        return None


def person_name(user_id: str) -> str:
    p = person_public(user_id)
    return (p or {}).get("name") or (p or {}).get("email") or user_id


def register(email: str, password: str, name: str, idempotency_key: Optional[str] = None) -> dict[str, Any]:
    from .state import idempotent_get, idempotent_put
    if not isinstance(email, str) or "@" not in email:
        raise unprocessable("email must be an email address", "email")
    if not isinstance(name, str) or not name.strip():
        raise unprocessable("name is required", "name")
    validate_password(password, "password", email)
    st = store()
    if idempotency_key:
        existing = idempotent_get(st, "", "register", idempotency_key)
        if existing is not None:
            return existing
    prepared = prepare_password(password)
    row = _call(accounts().register, email.strip().lower(), prepared, name.strip())
    response = {
        "user_id": row["id"], "email": row["email"], "name": row["name"],
        "password_policy": (
            f"Passwords must be {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters long; "
            "shorter or longer passwords are refused."
        ),
    }
    if idempotency_key:
        try:
            with st.transaction() as t:
                idempotent_put(t, "", "register", idempotency_key, response)
        except Exception:
            pass
    # Raise the one-time email-confirmation notice through notification only (never in the reply).
    # The deploy-named FIRST_ADMIN_EMAIL address is the operator's out-of-band confirmation, so that
    # account is confirmed through the one-time link internally and told by a notice with no token.
    try:
        from .notifications import enqueue_notice
        settings = get_settings()
        start = _call(accounts().start_confirm, row["email"])
        token = start.get("token")
        if settings.first_admin_email and row["email"].lower() == settings.first_admin_email:
            if token:
                _call(accounts().confirm_email, token)
            enqueue_notice("", row["id"], row["email"], "system", "Account e-mail address confirmed",
                           "This address matches the deploy setting FIRST_ADMIN_EMAIL, so it is confirmed "
                           "and you may call POST /api/onboarding/organization with confirm_email equal to it.",
                           None)
        elif token:
            enqueue_notice("", row["id"], row["email"], "system", "Confirm your email address",
                           f"One-time email confirmation token: {token}\nPOST it to /api/auth/confirm-email/confirm.", None)
    except Exception:
        pass
    return response


def login(email: str, password: str, mfa_code: Optional[str] = None) -> dict[str, Any]:
    if not isinstance(email, str) or not email.strip():
        raise unprocessable("email is required", "email")
    if not isinstance(password, str) or not password:
        raise unprocessable("password is required", "password")
    prepared = prepare_password(password)
    kwargs: dict[str, Any] = {}
    if mfa_code not in (None, ""):
        kwargs["code"] = str(mfa_code)
    pair = _call(accounts().sign_in, email.strip().lower(), prepared, **kwargs)
    who = _call(accounts().who, pair["access_token"])
    membership = membership_of(who["id"])
    identity = Identity(who["id"], who["email"], who.get("name") or "", who.get("role") or "user", bool(who.get("confirmed")),
                        who.get("session") or pair.get("session") or "", pair["access_token"],
                        membership.get("customer_id") if membership else None, membership.get("role") if membership else None)
    return {
        "access_token": pair["access_token"], "refresh_token": pair["refresh_token"], "expires_in": pair["expires_in"],
        "user_id": who["id"], "email": who["email"], "name": who.get("name") or "",
        "customer_id": identity.customer_id, "role": effective_role(identity),
    }


def refresh(refresh_token: str) -> dict[str, Any]:
    if not isinstance(refresh_token, str) or not refresh_token:
        raise unprocessable("refresh_token is required", "refresh_token")
    pair = _call(accounts().refresh, refresh_token)
    who = _call(accounts().who, pair["access_token"])
    membership = membership_of(who["id"])
    return {
        "access_token": pair["access_token"], "refresh_token": pair["refresh_token"], "expires_in": pair["expires_in"],
        "user_id": who["id"], "email": who["email"], "customer_id": membership.get("customer_id") if membership else None,
    }


def logout(access_token: str) -> dict[str, Any]:
    try:
        accounts().sign_out(access_token=access_token)
        return {"signed_out": True}
    except AccountsRefused:
        return {"signed_out": True}
    except AccountsError as exc:
        raise AppError(503, str(exc)) from exc


def change_password(access_token: str, old_password: str, new_password: str, email: str) -> dict[str, Any]:
    if not isinstance(old_password, str) or not old_password:
        raise unprocessable("old_password is required", "old_password")
    validate_password(new_password, "new_password", email)
    res = _call(accounts().change_password, access_token, prepare_password(old_password), prepare_password(new_password))
    ended = int(res.get("ended", 0))
    return {"changed": True, "other_sessions_ended": ended > 0, "sessions_ended": ended}


def sessions(access_token: str) -> list[dict[str, Any]]:
    return _call(accounts().sessions, access_token)


def start_reset(email: str) -> dict[str, Any]:
    if not isinstance(email, str) or not email.strip():
        raise unprocessable("email is required", "email")
    person = _call(accounts().person, email.strip().lower())
    if not person or person.get("blocked"):
        raise not_found("account")
    res = _call(accounts().start_reset, email.strip().lower())
    token = res.get("token")
    if token:
        from .notifications import enqueue_notice
        enqueue_notice("", person["id"], person["email"], "system", "Reset your password",
                       f"One-time password reset token: {token}\nPOST it with new_password to /api/auth/reset-password.", None)
    return {"message": "a one-time reset link was sent to the address held for this account"}


def finish_reset(token: str, new_password: str) -> dict[str, Any]:
    if not isinstance(token, str) or not token.strip():
        raise unprocessable("token is required", "token")
    validate_password(new_password, "new_password")
    _call(accounts().finish_reset, token.strip(), prepare_password(new_password))
    return {"changed": True}


def start_confirm(email: str) -> dict[str, Any]:
    if not isinstance(email, str) or not email.strip():
        raise unprocessable("email is required", "email")
    person = _call(accounts().person, email.strip().lower())
    if not person or person.get("blocked"):
        raise not_found("account")
    if person.get("confirmed"):
        raise AppError(409, "the email is already confirmed")
    res = _call(accounts().start_confirm, email.strip().lower())
    token = res.get("token")
    if token:
        from .notifications import enqueue_notice
        enqueue_notice("", person["id"], person["email"], "system", "Confirm your email address",
                       f"One-time email confirmation token: {token}\nPOST it to /api/auth/confirm-email/confirm.", None)
    return {"message": "a one-time confirmation link was sent to the address held for this account"}


def confirm_email(token: str) -> dict[str, Any]:
    if not isinstance(token, str) or not token.strip():
        raise unprocessable("token is required", "token")
    person = _call(accounts().confirm_email, token.strip())
    return {"confirmed": True, "email": person.get("email")}


def mark_email_confirmed_for_deploy_named_admin(email: str) -> bool:
    """Mark the deploy-named FIRST_ADMIN_EMAIL address confirmed through the block's own one-time link."""
    try:
        res = _call(accounts().start_confirm, email.strip().lower())
        token = res.get("token")
        if token:
            _call(accounts().confirm_email, token)
        person = person_public(email.strip().lower()) or {}
        return bool(person.get("confirmed"))
    except Exception:
        return False


def totp_setup(identity: Identity) -> dict[str, Any]:
    res = _call(accounts().start_totp, identity.user_id, issuer="Concrete Pour Platform")
    return {"secret": res.get("secret"), "uri": res.get("uri"), "totp_enabled": False}


def totp_confirm(identity: Identity, code: str) -> dict[str, Any]:
    if not isinstance(code, str) or not code.strip():
        raise unprocessable("code is required", "code")
    try:
        res = _call(accounts().confirm_totp, identity.user_id, code.strip())
    except AppError as exc:
        if exc.status_code == 401:
            # A wrong enrolment code is a value error naming the code field, not a sign-in failure.
            raise unprocessable("the authenticator code is wrong: check the phone's clock and take the next one", "code") from exc
        raise
    return {"totp_enabled": bool(res.get("totp_enabled"))}


def totp_stop(identity: Identity, password: str, mfa_code: Optional[str] = None) -> dict[str, Any]:
    if not isinstance(password, str) or not password:
        raise unprocessable("password is required", "password")
    person = person_public(identity.user_id) or {}
    if not person.get("totp_enabled"):
        # Codes are already off: prove the password, then answer idempotently that they stay off.
        pair = _call(accounts().sign_in, identity.email.strip().lower(), prepare_password(password))
        try:
            _call(accounts().sign_out, access_token=pair["access_token"])
        except Exception:
            pass
        return {"totp_enabled": False}
    if not isinstance(mfa_code, str) or not mfa_code.strip():
        raise unprocessable("mfa_code is required while authenticator codes are on", "mfa_code")
    res = _call(accounts().stop_totp, identity.user_id, prepare_password(password), mfa_code.strip())
    return {"totp_enabled": bool(res.get("totp_enabled"))}


def clear_totp_for(user_id: str) -> dict[str, Any]:
    res = _call(accounts().clear_totp, user_id)
    return {"totp_enabled": bool(res.get("totp_enabled"))}


def block_account(user_id: str) -> dict[str, Any]:
    return _call(accounts().block, user_id)


def person_blocked(user_id: str) -> bool:
    p = person_public(user_id)
    return bool(p and p.get("blocked"))


async def read_json(request: Request) -> dict[str, Any]:
    """Read one JSON object from a request, refusing a missing or non-object body with HTTP 422."""
    try:
        data = await request.json()
    except Exception:
        raise unprocessable("request body must be a JSON object")
    if not isinstance(data, dict):
        raise unprocessable("request body must be a JSON object")
    return data


async def read_optional_json(request: Request) -> dict[str, Any]:
    """Read an optional JSON body: an empty body is an empty object."""
    raw = await request.body()
    if not raw or not raw.strip():
        return {}
    try:
        data = await request.json()
    except Exception:
        raise unprocessable("request body must be a JSON object")
    if not isinstance(data, dict):
        raise unprocessable("request body must be a JSON object")
    return data
