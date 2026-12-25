"""Adapter over the whole user_auth block and the sign-in routes.

Passwords are hashed and checked inside the block; AUTH_SECRET comes only from the deploy
environment. The product states password limits of 12 to 128 characters and refuses both
ends in words. The first administrator is the email FLEET101_FIRST_ADMIN_EMAIL names and
nobody else: while it names nobody the product has no owner and registration is refused 403.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request

from factory_stamped import store_blocks

from . import config, db, rbac, validation
from .errors import ProductError, conflict, field_error, forbidden, not_found, unauthorized, unavailable
from .scope import Viewer


def _user_auth():
    return store_blocks.load("user_auth")


_ua = _user_auth()
Accounts = _ua.Accounts
Refused = _ua.Refused
AccountsError = _ua.AccountsError

_ACCOUNT_CUSTOMER = "fleet101"
_ACCOUNT_ROLES = ("renter", "owner")

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {"key": None, "accounts": None}

router = APIRouter()


def accounts() -> Any:
    url = config.database_url()
    secret = config.auth_secret()
    key = (url, secret)
    with _LOCK:
        if _STATE["accounts"] is None or _STATE["key"] != key:
            _STATE["accounts"] = _user_auth().Accounts(
                database=url, secret=secret, customer=_ACCOUNT_CUSTOMER, roles=_ACCOUNT_ROLES,
            )
            _STATE["key"] = key
        return _STATE["accounts"]


def block_password(password: str) -> str:
    """The password form handed to the sign-in block.

    The block hashes with bcrypt, which looks at 72 bytes at most. Passwords of 12 to 128
    characters are allowed by the product, so a longer one is first reduced to a 64-character
    SHA-256 digest; the same transformation is applied wherever a password is set or checked.
    """
    raw = password.encode("utf-8", "surrogatepass")
    if len(raw) <= 72:
        return password
    return hashlib.sha256(raw).hexdigest()


def _map_refused(exc: Refused, *, field: str = "password") -> ProductError:
    code = getattr(exc, "code", "") or ""
    reason = str(exc) or "the request was refused"
    if code in ("invalid credentials", "not signed in"):
        return unauthorized(reason)
    if code == "account blocked":
        return forbidden("this account has been closed")
    if code == "not allowed":
        return forbidden(reason)
    if code == "too many tries":
        extra = {"wait_s": getattr(exc, "wait_s", None)} if getattr(exc, "wait_s", None) else None
        return ProductError(429, reason, extra=extra)
    if code == "email already registered":
        return field_error("email", "this email has an account already")
    if code == "bad input":
        text = reason.lower()
        if "email" in text:
            return field_error("email", reason)
        if "password" in text:
            return field_error("password" if field == "password" else field, reason)
        return field_error(field, reason)
    if code in ("invalid link",):
        return field_error("token", reason)
    if code in ("invalid refresh token",):
        return unauthorized(reason)
    if code in ("unknown user", "unknown session"):
        return not_found(reason)
    return ProductError(422, reason, field=field)


def _map_accounts_error(exc: Exception) -> ProductError:
    if isinstance(exc, Refused):
        return _map_refused(exc)
    return unavailable(f"sign-in is unavailable: {exc}")


def get_viewer(request: Request) -> Viewer:
    """Every route that is not declared open asks for a signed-in caller here."""
    header = request.headers.get("Authorization") or ""
    if not header.lower().startswith("bearer "):
        raise unauthorized("sign in first: send Authorization: Bearer <access_token>")
    token = header[7:].strip()
    if not token:
        raise unauthorized("sign in first: send Authorization: Bearer <access_token>")
    try:
        accts = accounts()
        who = accts.who(token)
    except Refused as exc:
        raise _map_refused(exc) from exc
    except config.ConfigError as exc:
        raise unavailable(str(exc)) from exc
    except AccountsError as exc:
        raise unavailable(f"sign-in is unavailable: {exc}") from exc
    contact = db.contact_by_user(who["id"])
    if not contact:
        raise unauthorized("this account is not attached to a customer")
    role = who.get("role") or contact.get("role") or rbac.RENTER_ROLE
    return Viewer(
        user_id=who["id"], tenant_id=contact["tenant_id"], role=role, email=who.get("email") or contact.get("email") or "",
        name=contact.get("name") or who.get("name") or "", phone=contact.get("phone") or "",
        address=contact.get("address") or "", company_name=contact.get("company_name") or "",
        session=who.get("session") or "", token=token,
    )


def require_viewer(viewer: Viewer = Depends(get_viewer)) -> Viewer:
    return viewer


def _owner_step(email: str, password: str, name: str) -> dict[str, Any]:
    """Create the first administrator (the person FLEET101_FIRST_ADMIN_EMAIL names) and its tenant."""
    configured = config.first_admin_email()
    if not configured:
        raise forbidden(
            "FLEET101_FIRST_ADMIN_EMAIL is not set: the product runs with no owner and registration is closed"
        )
    email = email.strip().lower()
    if email != configured:
        raise forbidden("registration is only open to the email FLEET101_FIRST_ADMIN_EMAIL names")
    if db.any_owner_exists():
        raise conflict("an owner already exists for this product")
    validation.validate_password(password, "password")
    name = validation.need_str(name, "name", max_len=255)
    try:
        accts = accounts()
        person = accts.register(email, block_password(password), name=name, role=rbac.OWNER_ROLE)
    except Refused as exc:
        raise _map_refused(exc) from exc
    except AccountsError as exc:
        raise unavailable(f"the account could not be saved: {exc}") from exc
    tenant_id = rbac.new_tenant_id()
    rbac.create_tenant(tenant_id, person["id"], name or email)
    now = __import__("app.timeutil", fromlist=["now_iso"]).now_iso()
    tdb = db.tenant_db(tenant_id)
    tdb.insert("customer_contacts", {
        "tenant_id": tenant_id, "user_id": person["id"], "email": email, "name": name,
        "company_name": "", "phone": "", "address": "", "role": rbac.OWNER_ROLE,
        "created_at": now, "updated_at": now,
    })
    from .audit_adapter import log as audit_log

    audit_log(tenant_id, person["id"], "owner.registered", resource_type="customer", resource_id=tenant_id,
              details={"email": email})
    return person


# ---------------------------------------------------------------- routes

@router.post("/auth/register")
def register(body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["email", "password", "name"])
    email = validation.need_str(body.get("email"), "email", max_len=254).lower()
    password = validation.validate_password(body.get("password"), "password")
    name = validation.need_str(body.get("name"), "name", max_len=255)
    person = _owner_step(email, password, name)
    contact = db.contact_by_user(person["id"])
    return {
        "id": person["id"], "email": person["email"], "role": rbac.OWNER_ROLE,
        "name": name, "customer_id": contact["tenant_id"],
    }


@router.post("/auth/login")
def login(body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["email", "password"])
    email = validation.need_str(body.get("email"), "email", max_len=254).lower()
    password = validation.need_str(body.get("password"), "password", max_len=512)
    try:
        accts = accounts()
        pair = accts.sign_in(email, block_password(password))
        who = accts.who(pair["access_token"])
    except Refused as exc:
        raise _map_refused(exc) from exc
    except AccountsError as exc:
        raise unavailable(f"sign-in is unavailable: {exc}") from exc
    contact = db.contact_by_user(who["id"])
    if not contact:
        raise unauthorized("this account is not attached to a customer")
    return {
        "access_token": pair["access_token"], "refresh_token": pair["refresh_token"],
        "expires_in": pair["expires_in"], "user_id": who["id"], "email": who["email"],
        "role": who["role"], "customer_id": contact["tenant_id"],
    }


@router.post("/auth/change-password")
def change_password(viewer: Viewer = Depends(require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["old_password", "new_password"])
    old_password = validation.need_str(body.get("old_password"), "old_password", max_len=512)
    new_password = validation.validate_password(body.get("new_password"), "new_password")
    try:
        out = accounts().change_password(viewer.token, block_password(old_password), block_password(new_password))
    except Refused as exc:
        err = _map_refused(exc, field="new_password")
        if getattr(exc, "code", "") == "invalid credentials":
            raise ProductError(403, "the present password is wrong", field="old_password") from exc
        raise err from exc
    except AccountsError as exc:
        raise unavailable(f"the password could not be changed: {exc}") from exc
    from .audit_adapter import log as audit_log

    audit_log(viewer.tenant_id, viewer.user_id, "user.password_changed", resource_type="user", resource_id=viewer.user_id)
    return {"changed": True, "ended_sessions": int(out.get("ended") or 0)}


@router.post("/auth/start-reset")
def start_reset(request: Request, body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["email"])
    email = validation.need_str(body.get("email"), "email", max_len=254).lower()
    token = None
    try:
        out = accounts().start_reset(email)
        token = out.get("token")
    except Refused as exc:
        # an invalid address shape is the one thing we refuse; anything else stays silent
        if getattr(exc, "code", "") == "bad input":
            raise field_error("email", str(exc)) from exc
        token = None
    except AccountsError:
        token = None
    if token:
        base = str(request.base_url).rstrip("/")
        from .notifications import send_reset_email

        # The one-time link is stored by the sign-in block already; the email is sent in the
        # background so a slow mail service delays its own message and not the person's answer.
        link = f"{base}/?reset_token={token}"
        threading.Thread(target=send_reset_email, args=(email, token, link), daemon=True,
                         name="fleet101-reset-email").start()
    return {
        "sent": True,
        "message": "If that email has an account, a reset link has been sent.",
    }


@router.post("/auth/finish-reset")
def finish_reset(body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    validation.require_fields(body, ["token", "new_password"])
    token = validation.need_str(body.get("token"), "token", max_len=512)
    new_password = validation.validate_password(body.get("new_password"), "new_password")
    try:
        out = accounts().finish_reset(token, block_password(new_password))
    except Refused as exc:
        if getattr(exc, "code", "") == "bad input":
            text = str(exc).lower()
            field = "new_password" if "password" in text else "token"
            raise field_error(field, str(exc)) from exc
        raise _map_refused(exc, field="token") from exc
    except AccountsError as exc:
        raise unavailable(f"the password could not be reset: {exc}") from exc
    return {"changed": bool(out.get("changed", True))}
