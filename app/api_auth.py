"""Opening the shop, signing in, sessions, passwords, staff accounts and roles."""

from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from . import audit, auth, clock, events, notifications, rbac, settings, store, validators
from .errors import AppError, Conflict, Forbidden, Invalid, NotFound

router = APIRouter()

REFRESH_COOKIE = "hiredesk_refresh"


def _caller(authorization: str | None):
    from . import deps
    return deps.caller_from_header(authorization)


def _cookie(response: JSONResponse, token: str | None) -> JSONResponse:
    if token:
        response.set_cookie(REFRESH_COOKIE, token, httponly=True, samesite="lax", path="/", max_age=604800)
    else:
        response.delete_cookie(REFRESH_COOKIE, path="/")
    return response


def _staff_row(shop_id: str, staff_id: str) -> dict | None:
    """The staff account named by the id POST /api/staff gave (user_id), or by its staff_id."""
    database = store.get()
    rows = database.read("staff", {"shop_id": shop_id, "user_id": staff_id}, limit=1)
    if not rows:
        rows = database.read("staff", {"shop_id": shop_id, "staff_id": staff_id}, limit=1)
    return rows[0] if rows else None


def _active_rows(user_id: str) -> list[dict]:
    return [row for row in store.get().read("staff", {"user_id": user_id}, order="id") if row["state"] == "active"]


def _choose_shop(user_id: str) -> dict | None:
    rows = _active_rows(user_id)
    if not rows:
        return None
    chosen = next((row for row in rows if row.get("active")), rows[0])
    if not chosen.get("active"):
        store.get().update("staff", {"active": True}, {"staff_id": chosen["staff_id"]})
    return chosen


@router.post("/api/install/bootstrap")
async def bootstrap(body: dict | None = None):
    data = validators.as_object(body)
    shop_name = validators.req_text(data, "shop_name", max_len=255)
    admin_name = validators.req_text(data, "admin_name", max_len=255)
    email = validators.req_text(data, "email", max_len=254)
    password = validators.req_text(data, "password", max_len=200)
    setup_code = validators.req_text(data, "setup_code", max_len=200)
    auth.check_password_form(password)
    named_email = settings.install_admin_email()
    named_code = settings.install_admin_setup_code()
    if not named_email:
        raise Forbidden("this installation names no first administrator: INSTALL_ADMIN_EMAIL is not set")
    if not named_code:
        raise Forbidden("this installation holds no setup code: INSTALL_ADMIN_SETUP_CODE is not set")
    email_ok = hmac.compare_digest(email.strip().casefold(), named_email.strip().casefold())
    code_ok = hmac.compare_digest(setup_code.strip(), named_code.strip())
    if not (email_ok and code_ok):
        raise Forbidden("the setup code or the e-mail is not the one this installation names")
    database = store.get()
    already = [row for row in database.read("staff", {"is_installation_admin": True})]
    if already:
        raise Conflict("the installation administrator was already made; the setup code works once")
    person = auth.register(email, password, admin_name, "manager")
    shop_id = uuid.uuid4().hex
    now = clock.now()
    try:
        with store.transaction() as t:
            if t.read("staff", {"is_installation_admin": True}):
                raise Conflict("the installation administrator was already made; the setup code works once")
            t.insert("shops", {"shop_id": shop_id, "name": shop_name, "created_at": now, "created_by": person["id"]})
            t.insert("staff", {
                "staff_id": uuid.uuid4().hex, "shop_id": shop_id, "user_id": person["id"], "name": admin_name,
                "email": person["email"], "role": "manager", "state": "active", "is_installation_admin": True,
                "active": True, "created_at": now, "created_by": person["id"],
            })
        rbac.open_shop(shop_id, person["id"], shop_name)
    except store.TryAgain:
        raise Conflict("another change was in the way: try again") from None
    audit.record(shop_id, person["id"], "shop.opened", resource_type="shop", resource_id=shop_id,
                 details={"name": shop_name, "installation_admin": True})
    return {
        "shop_id": shop_id,
        "user_id": person["id"],
        "email": person["email"],
        "role": "manager",
        "is_installation_admin": True,
    }


@router.post("/api/auth/login")
async def login(body: dict | None = None):
    data = validators.as_object(body)
    email = validators.req_text(data, "email", max_len=254)
    password = validators.req_text(data, "password", max_len=200)
    device = validators.opt_text(data, "device", max_len=120) or ""
    pair = auth.sign_in(email, password, device=device)
    token = pair["access_token"]
    person = auth.who(token)
    staff = _choose_shop(person["id"])
    if staff is None:
        try:
            auth.sign_out(token)
        except Exception:  # noqa: BLE001
            pass
        raise Forbidden("this account belongs to no shop any more")
    response = JSONResponse({
        "access_token": token,
        "refresh_token": pair.get("refresh_token"),
        "expires_in": pair.get("expires_in"),
        "user_id": person["id"],
        "role": staff["role"],
        "shop_id": staff["shop_id"],
    })
    return _cookie(response, pair.get("refresh_token"))


@router.post("/api/auth/refresh")
async def refresh_route(request: Request, body: dict | None = None):
    data = validators.as_object(body)
    token = data.get("refresh_token") or request.cookies.get(REFRESH_COOKIE)
    if not isinstance(token, str) or not token.strip():
        raise AppError("sign in again: there is no refresh token", status=401)
    pair = auth.refresh(token.strip())
    response = JSONResponse({"access_token": pair["access_token"], "expires_in": pair.get("expires_in")})
    return _cookie(response, pair.get("refresh_token"))


@router.post("/api/auth/logout")
async def logout(request: Request, authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    try:
        auth.sign_out(token, request.cookies.get(REFRESH_COOKIE))
    except AppError as exc:
        if exc.status == 401:
            pass
        else:
            raise
    response = JSONResponse({"signed_out": True})
    return _cookie(response, None)


def _bearer(authorization: str | None) -> str:
    from . import deps
    return deps.bearer(authorization)


@router.post("/api/auth/logout-all")
async def logout_all(request: Request, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    ended = auth.end_all_sessions(caller.user_id)
    response = JSONResponse({"ended": int((ended or {}).get("ended") or 0)})
    return _cookie(response, None)


@router.post("/api/auth/change-password")
async def change_password(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    data = validators.as_object(body)
    old_password = validators.req_text(data, "old_password", max_len=200)
    new_password = validators.req_text(data, "new_password", max_len=200)
    auth.change_password(caller.token, old_password, new_password)
    audit.record(caller.shop_id, caller.user_id, "account.password_changed", resource_type="staff",
                 resource_id=caller.staff_id, details={})
    return {"changed": True}


@router.post("/api/auth/forgot")
async def forgot(body: dict | None = None):
    data = validators.as_object(body)
    email = validators.req_text(data, "email", max_len=254)
    message = "If that e-mail has an open account, a message with a link to set a new password has been sent to it."
    token = None
    person = auth.find_person(email)
    if person and not person.get("blocked"):
        token = auth.start_reset(email)
    if token:
        base = settings.platform_base_url()
        link = f"{base}/reset?token={token}" if base else f"/reset?token={token}"
        subject = "Reset your HireDesk password"
        text = (
            f"Hello {person.get('name') or 'there'}, a new password was asked for your HireDesk account. "
            f"Open this link within the hour to set a new password: {link} "
            "If you did not ask for this, you can ignore this message; your password stays as it is."
        )
        try:
            notifications.send_notice(_shop_of(person), person["email"], "password_reset", subject, text)
        except Exception:  # noqa: BLE001 - the answer is the same either way
            pass
    return {"message": message}


def _shop_of(person: dict) -> str:
    rows = _active_rows(person["id"])
    if rows:
        return rows[0]["shop_id"]
    all_rows = store.get().read("staff", {"user_id": person["id"]}, limit=1)
    return all_rows[0]["shop_id"] if all_rows else "installation"


@router.post("/api/auth/reset")
async def reset(body: dict | None = None):
    data = validators.as_object(body)
    token = validators.req_text(data, "token", max_len=400)
    new_password = validators.req_text(data, "new_password", max_len=200)
    result = auth.finish_reset(token, new_password)
    return {"changed": True, "user_id": result.get("user_id") or _person_of_token(result)}


def _person_of_token(result: dict):
    return result.get("user_id")


@router.get("/api/me")
async def me(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    return {
        "user_id": caller.user_id,
        "email": caller.email,
        "name": caller.name,
        "role": caller.role,
        "shop_id": caller.shop_id,
        "shop_name": caller.shop_name,
        "is_installation_admin": caller.is_installation_admin,
    }


@router.get("/api/shops")
async def get_shops(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    rows = _active_rows(caller.user_id)
    database = store.get()
    out = []
    for row in rows:
        shops = database.read("shops", {"shop_id": row["shop_id"]}, limit=1)
        out.append({"shop_id": row["shop_id"], "name": shops[0]["name"] if shops else "",
                    "role": row["role"]})
    return {"shops": out}


@router.post("/api/shops")
async def post_shop(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    data = validators.as_object(body)
    name = validators.req_text(data, "name", max_len=255)
    manager_email = validators.opt_text(data, "manager_email", max_len=254)
    manager_user_id = caller.user_id
    manager_name = caller.name
    manager_address = caller.email
    if manager_email:
        if not caller.is_installation_admin:
            raise Forbidden("only the installation administrator names another person as a shop's first manager")
        person = auth.find_person(manager_email)
        if not person:
            raise NotFound("there is no account with that e-mail; make the account first")
        if person.get("blocked"):
            raise Conflict("that account is closed")
        manager_user_id = person["id"]
        manager_name = person.get("name") or manager_email
        manager_address = person["email"]
    shop_id = uuid.uuid4().hex
    now = clock.now()
    with store.transaction() as t:
        t.insert("shops", {"shop_id": shop_id, "name": name, "created_at": now, "created_by": caller.user_id})
        for other in t.read("staff", {"user_id": manager_user_id}):
            if other.get("active"):
                t.update("staff", {"active": False}, {"staff_id": other["staff_id"]})
        t.insert("staff", {
            "staff_id": uuid.uuid4().hex, "shop_id": shop_id, "user_id": manager_user_id, "name": manager_name,
            "email": manager_address, "role": "manager", "state": "active",
            "is_installation_admin": bool(caller.is_installation_admin and manager_user_id == caller.user_id),
            "active": True, "created_at": now, "created_by": caller.user_id,
        })
    rbac.open_shop(shop_id, manager_user_id, name)
    audit.record(shop_id, caller.user_id, "shop.opened", resource_type="shop", resource_id=shop_id,
                 details={"name": name, "manager_id": manager_user_id})
    return {"shop_id": shop_id, "name": name, "manager_id": manager_user_id, "role": "manager"}


@router.post("/api/shops/select")
async def select_shop(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    data = validators.as_object(body)
    shop_id = validators.req_id(data, "shop_id")
    rows = [row for row in _active_rows(caller.user_id) if row["shop_id"] == shop_id]
    if not rows:
        raise NotFound("there is no such shop for you")
    database = store.get()
    for row in _active_rows(caller.user_id):
        database.update("staff", {"active": row["shop_id"] == shop_id}, {"staff_id": row["staff_id"]})
    shops = database.read("shops", {"shop_id": shop_id}, limit=1)
    return {"shop_id": shop_id, "name": shops[0]["name"] if shops else "", "role": rows[0]["role"]}


@router.post("/api/staff")
async def post_staff(body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager adds a staff account")
    data = validators.as_object(body)
    name = validators.req_text(data, "name", max_len=255)
    email = validators.req_text(data, "email", max_len=254)
    password = validators.req_text(data, "password", max_len=200)
    role = validators.req_choice(data, "role", auth.ROLES)
    auth.check_password_form(password)
    if email.count("@") != 1 or " " in email or "." not in email.partition("@")[2]:
        raise Invalid("email must be an e-mail address", field="email")
    person = auth.register(email, password, name, role)
    shop_id = caller.shop_id
    now = clock.now()
    staff_id = uuid.uuid4().hex
    try:
        with store.transaction() as t:
            if t.read("staff", {"shop_id": shop_id, "user_id": person["id"]}, limit=1):
                raise Conflict("that person is already a member of this shop")
            t.insert("staff", {
                "staff_id": staff_id, "shop_id": shop_id, "user_id": person["id"], "name": name,
                "email": person["email"], "role": role, "state": "active", "is_installation_admin": False,
                "active": False, "created_at": now, "created_by": caller.user_id,
            })
        rbac.add_member(shop_id, person["id"], role, asked_by=caller.user_id)
    except store.TryAgain:
        raise Conflict("another change was in the way: try again") from None
    audit.record(shop_id, caller.user_id, "staff.added", resource_type="staff", resource_id=staff_id,
                 details={"user_id": person["id"], "role": role})
    return {"user_id": person["id"], "name": name, "email": person["email"], "role": role, "shop_id": shop_id}


@router.get("/api/staff")
async def get_staff(authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager lists staff accounts")
    rows = store.get().read("staff", {"shop_id": caller.shop_id}, order="id")
    return {"staff": [{
        "staff_id": row["staff_id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "state": row["state"],
        "closed_at": clock.local_iso(row.get("closed_at")),
    } for row in rows]}


@router.post("/api/staff/{staff_id}/role")
async def post_role(staff_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager changes a role")
    data = validators.as_object(body)
    role = validators.req_choice(data, "role", auth.ROLES)
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("staff", {"shop_id": shop_id, "user_id": staff_id}, limit=1) or t.read(
            "staff", {"shop_id": shop_id, "staff_id": staff_id}, limit=1)
        if not rows:
            raise NotFound("there is no such staff account in this shop")
        row = rows[0]
        if row["state"] != "active":
            raise Conflict("this account is closed; a closed account is not given another role")
        if row["role"] == role:
            raise Conflict(f"this person is already {role}")
        if row["role"] == "manager" and role != "manager":
            managers = [m for m in t.read("staff", {"shop_id": shop_id, "role": "manager", "state": "active"})]
            if len(managers) <= 1:
                raise Conflict("this is the last manager of the shop: demoting the last manager is refused")
        t.update("staff", {"role": role}, {"shop_id": shop_id, "staff_id": row["staff_id"]})
        staff_id = row["staff_id"]
    auth.set_role(row["user_id"], role)
    rbac.change_member(shop_id, row["user_id"], role, asked_by=caller.user_id)
    audit.record(shop_id, caller.user_id, "staff.role_changed", resource_type="staff", resource_id=staff_id,
                 details={"user_id": row["user_id"], "old_role": row["role"], "new_role": role})
    return {"staff_id": staff_id, "role": role}


@router.post("/api/staff/{staff_id}/close")
async def close_staff(staff_id: str, body: dict | None = None, authorization: str | None = Header(default=None)):
    caller = _caller(authorization)
    if caller.role != "manager":
        raise Forbidden("only the shop manager closes a staff account")
    data = validators.as_object(body)
    reason = validators.req_text(data, "reason", max_len=500)
    shop_id = caller.shop_id
    now = clock.now()
    with store.transaction() as t:
        rows = t.read("staff", {"shop_id": shop_id, "user_id": staff_id}, limit=1) or t.read(
            "staff", {"shop_id": shop_id, "staff_id": staff_id}, limit=1)
        if not rows:
            raise NotFound("there is no such staff account in this shop")
        row = rows[0]
        if row["user_id"] == caller.user_id:
            raise Conflict("you cannot close your own account")
        if row["state"] == "closed":
            raise Conflict("this account was already closed; closure is final")
        if row["role"] == "manager":
            managers = [m for m in t.read("staff", {"shop_id": shop_id, "role": "manager", "state": "active"})]
            if len(managers) <= 1:
                raise Conflict("this is the last manager of the shop and is not closed")
        t.update("staff", {"state": "closed", "closed_at": now, "closed_by": caller.user_id,
                           "close_reason": reason, "active": False},
                 {"shop_id": shop_id, "staff_id": row["staff_id"]})
        staff_id = row["staff_id"]
    auth.block(row["user_id"])
    try:
        rbac.change_member(shop_id, row["user_id"], "counter", asked_by=caller.user_id)
    except AppError:
        pass
    audit.record(shop_id, caller.user_id, "staff.closed", resource_type="staff", resource_id=staff_id,
                 details={"user_id": row["user_id"], "reason": reason})
    events.account_closed(shop_id, {"user_id": row["user_id"], "name": row["name"]})
    return {"staff_id": staff_id, "state": "closed", "closed_at": now.isoformat()}
