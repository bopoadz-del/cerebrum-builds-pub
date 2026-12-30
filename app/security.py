"""Resolves the Bearer access token through user_auth, loads the active staff
row, takes user id and shop id only from the session, checks rights through
tenancy, answers 401 without a valid sign-in and 404 for another shop's record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Header, HTTPException

from app import accounts, clock, db, money, tenancy


@dataclass
class CurrentUser:
    user_id: str
    shop_id: str | None
    name: str
    email: str
    role: str
    token: str
    session: str | None = None

    @property
    def is_platform_admin(self) -> bool:
        return self.role == "platform_admin"


def refuse(status: int, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def not_found(what: str = "record") -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found")


def sign_in_required() -> HTTPException:
    return HTTPException(status_code=401, detail="sign-in required")


def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    if not authorization or not authorization.strip().lower().startswith("bearer "):
        raise sign_in_required()
    token = authorization.strip()[7:].strip()
    if not token:
        raise sign_in_required()
    try:
        person = accounts.check(token)
    except accounts.AuthRefused:
        raise sign_in_required()
    user_id = person.get("id")
    if not user_id:
        raise sign_in_required()
    database = db.get_db()
    staff = db.one(database, "staff", {"user_id": user_id})
    if staff is not None:
        if (staff.get("status") or "") != "active":
            raise HTTPException(status_code=401, detail="this account is closed")
        return CurrentUser(
            user_id=user_id,
            shop_id=staff.get("shop_id"),
            name=staff.get("name") or person.get("name") or "",
            email=staff.get("email") or person.get("email") or "",
            role=staff.get("role") or "counter",
            token=token,
            session=person.get("session"),
        )
    admin = db.one(database, "platform_admins", {"user_id": user_id})
    if admin is not None:
        return CurrentUser(
            user_id=user_id,
            shop_id=None,
            name=admin.get("name") or person.get("name") or "",
            email=admin.get("email") or person.get("email") or "",
            role="platform_admin",
            token=token,
            session=person.get("session"),
        )
    raise HTTPException(status_code=401, detail="this account is not a member of any shop")


def require_shop(user: CurrentUser) -> str:
    if not user.shop_id:
        raise HTTPException(status_code=403, detail="this account belongs to no shop")
    return user.shop_id


def require_permission(user: CurrentUser, permission: str) -> str:
    shop_id = require_shop(user)
    if not tenancy.may(user.role, shop_id, user.user_id, permission):
        raise HTTPException(status_code=403, detail=f"your role ({user.role}) may not do this: {permission}")
    return shop_id


def require_role(user: CurrentUser, *roles: str) -> str:
    shop_id = require_shop(user)
    if user.role not in roles:
        raise HTTPException(status_code=403, detail=f"this needs one of these roles: {', '.join(roles)}")
    return shop_id


def unprocessable(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


def required_text(data: dict, field: str, label: str | None = None) -> str:
    value = data.get(field) if isinstance(data, dict) else None
    name = label or field
    if value is None:
        raise unprocessable(f"Field '{name}' is required")
    if isinstance(value, str):
        value = value.strip()
    if not isinstance(value, str) or not value:
        raise unprocessable(f"Field '{name}' is required")
    return value


def optional_text(data: dict, field: str, label: str | None = None) -> str | None:
    value = data.get(field) if isinstance(data, dict) else None
    name = label or field
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    raise unprocessable(f"Field '{name}' must be text")


def date_field(value: Any, field: str, required: bool = True):
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise unprocessable(f"Field '{field}' is required")
        return None
    try:
        return clock.parse_date(value, field)
    except ValueError as exc:
        raise unprocessable(f"Field '{field}': {exc}")


def money_field(value: Any, field: str, allow_zero: bool = False):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise unprocessable(f"Field '{field}' is required")
    try:
        return money.parse_amount(value, field, allow_zero=allow_zero)
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")
    except ValueError as exc:
        raise unprocessable(str(exc))


def fixed_choice(value: Any, field: str, choices: tuple[str, ...]) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise unprocessable(f"Field '{field}' is required")
    if not isinstance(value, str) or value not in choices:
        raise unprocessable(f"Field '{field}' must be one of: {', '.join(choices)}")
    return value
