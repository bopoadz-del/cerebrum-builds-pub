"""Adapter over the pulled multi_tenant_rbac block: customers, members, roles and permission checks."""

from __future__ import annotations

import threading
from typing import Any

from factory_stamped.store_blocks import load

from app.config import settings
from app.core import roles
from app.core.errors import AppError, forbidden, not_found, unavailable, unprocessable
from app.integrations import database_adapter

_rbac_block = load("multi_tenant_rbac")
Access = _rbac_block.Access
RbacRefused = _rbac_block.Refused

_TOUCH_LOCK = threading.Lock()
_TOUCHED: set[str] = set()


def _url() -> str:
    url = settings.database_url()
    if not url:
        raise unavailable("DATA_DIR or DATABASE_URL is not set")
    return url


def _open() -> Any:
    try:
        return Access(_url())
    except RbacRefused as exc:
        raise unavailable(f"The customer store refused the call: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - database or driver error
        raise unavailable("The customer store could not be reached") from exc


def _touch() -> None:
    url = _url()
    if url in _TOUCHED:
        return
    with _TOUCH_LOCK:
        if url in _TOUCHED:
            return
        access = _open()
        try:
            access.engine.dispose()
        finally:
            _TOUCHED.add(url)


def _map_refused(exc: Any) -> AppError:
    code = getattr(exc, "code", 400)
    reason = str(exc)
    if code == 404:
        return not_found(reason or "Record not found")
    if code == 403:
        return forbidden(reason)
    if code == 409:
        return AppError(409, reason)
    return unprocessable(reason)


def _call(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except RbacRefused as exc:
        raise _map_refused(exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise unavailable("The customer store could not complete the request") from exc


def create_customer(customer_id: str, owner_id: str, name: str) -> dict[str, Any]:
    access = _open()
    try:
        created = _call(
            access.create_customer,
            customer_id,
            owner_id,
            name,
            permissions=list(roles.ALL_PERMISSIONS),
            roles={role: list(perms) for role, perms in roles.ROLE_PERMISSIONS.items() if role != "owner"},
        )
    finally:
        access.engine.dispose()
    return created


def add_member(customer_id: str, user_id: str, role: str, asked_by: str) -> dict[str, Any]:
    access = _open()
    try:
        return _call(access.add_member, customer_id, user_id, role, asked_by=asked_by)
    finally:
        access.engine.dispose()


def change_member(customer_id: str, user_id: str, role: str, asked_by: str) -> dict[str, Any]:
    access = _open()
    try:
        return _call(access.change_member, customer_id, user_id, role, asked_by=asked_by)
    finally:
        access.engine.dispose()


def check_permission(customer_id: str, user_id: str, permission: str) -> tuple[bool, str]:
    access = _open()
    try:
        decision = access.check(customer_id, user_id, permission)
        return bool(decision), decision.reason
    finally:
        access.engine.dispose()


def require_permission(customer_id: str, user_id: str, permission: str) -> None:
    allowed, reason = check_permission(customer_id, user_id, permission)
    if not allowed:
        raise forbidden(f"You do not hold the right to do this: {reason}")


def customers() -> list[dict[str, Any]]:
    _touch()
    return database_adapter.read_rows("access_customers")


def installation_exists() -> bool:
    return bool(customers())


def members_of(customer_id: str) -> list[dict[str, Any]]:
    _touch()
    return database_adapter.read_rows("access_members", {"customer": customer_id})


def role_of(customer_id: str, user_id: str) -> str | None:
    rows = database_adapter.read_rows("access_members", {"customer": customer_id, "person": user_id})
    return rows[0]["role"] if rows else None


def people_in_customer(customer_id: str) -> list[dict[str, Any]]:
    from app.integrations import user_auth_adapter

    user_auth_adapter.ensure_tables()
    return database_adapter.read_rows("auth_people", {"customer": customer_id})


def other_eligible_decider_exists(
    customer_id: str,
    actor_id: str,
    eligible_roles: tuple[str, ...] | list[str],
) -> bool:
    eligible = set(eligible_roles)
    members = members_of(customer_id)
    if not members:
        return False
    from app.integrations import user_auth_adapter

    user_auth_adapter.ensure_tables()
    for member in members:
        person_id = member.get("person")
        if not person_id or person_id == actor_id:
            continue
        if member.get("role") not in eligible:
            continue
        people = database_adapter.read_rows("auth_people", {"id": person_id})
        if people and not bool(people[0].get("blocked")):
            return True
    return False


def active_owners(customer_id: str) -> list[dict[str, Any]]:
    from app.integrations import user_auth_adapter

    user_auth_adapter.ensure_tables()
    members = members_of(customer_id)
    owners = []
    for member in members:
        if member.get("role") != "owner":
            continue
        people = database_adapter.read_rows("auth_people", {"id": member.get("person")})
        if people and not bool(people[0].get("blocked")):
            owners.append(people[0])
    return owners
