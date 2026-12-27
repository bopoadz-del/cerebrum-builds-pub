"""Accounts, roles, customers, password rules and reset delivery."""

from __future__ import annotations

from typing import Any

from app.config import policy, settings
from app.core import auth
from app.core.errors import conflict, forbidden, not_found, unprocessable
from app.core.auth import Principal
from app.db import repo
from app.integrations import rbac_adapter, user_auth_adapter
from app.services import notifications_service


def _normal_email(email: Any) -> str:
    value = repo.require_text(email, "email").lower()
    if "@" not in value or value.startswith("@") or value.endswith("@") or " " in value:
        raise unprocessable("email must be a valid e-mail address", field="email")
    return value


def _ensure_email_free(email: str) -> None:
    if user_auth_adapter.find_people_by_email(email):
        raise unprocessable("That e-mail already has an account", field="email")


def _person_response(person: dict[str, Any], customer_id: str) -> dict[str, Any]:
    return {
        "user_id": person["id"],
        "customer_id": customer_id,
        "email": person["email"],
        "name": person["name"],
        "role": person["role"],
    }


def bootstrap_first_admin(email: str, name: str, password: str, tenant_name: str) -> dict[str, Any]:
    expected = settings.platform_admin_email()
    if not expected:
        raise forbidden("PLATFORM_ADMIN_EMAIL is empty, so the installation has no first administrator")
    normalized_email = _normal_email(email)
    if normalized_email != expected:
        raise forbidden("The first administrator must be the e-mail PLATFORM_ADMIN_EMAIL names")
    clean_name = repo.require_text(name, "name")
    clean_tenant = repo.require_text(tenant_name, "tenant_name")
    user_auth_adapter.check_password_rule(password, field="password")
    if rbac_adapter.installation_exists():
        raise conflict("The installation already has its first administrator")
    _ensure_email_free(normalized_email)
    customer_id = repo.new_id()
    person = user_auth_adapter.register_in_customer(
        customer_id,
        normalized_email,
        password,
        clean_name,
        "owner",
    )
    rbac_adapter.create_customer(customer_id, person["id"], clean_tenant)
    notifications_service.enable_for_new_user(customer_id, person["id"], normalized_email)
    return _person_response(person, customer_id)


def sign_in(email: str, password: str) -> dict[str, Any]:
    found = user_auth_adapter.sign_in(email, password)
    return {
        "access_token": found["access_token"],
        "refresh_token": found["refresh_token"],
        "user_id": found["user_id"],
        "customer_id": found["customer_id"],
        "role": found["role"],
        "expires_in": int(found.get("expires_in") or policy.ACCESS_TOKEN_SECONDS),
        "session_expires_at": found["session_expires_at"],
    }


def refresh(refresh_token: str) -> dict[str, Any]:
    found = user_auth_adapter.refresh(refresh_token)
    return {
        "access_token": found["access_token"],
        "refresh_token": found["refresh_token"],
        "expires_in": int(found.get("expires_in") or policy.ACCESS_TOKEN_SECONDS),
        "session_expires_at": found["session_expires_at"],
    }


def sign_out(principal: Principal) -> bool:
    return user_auth_adapter.logout(principal.access_token)


def change_password(principal: Principal, current_password: str, new_password: str) -> dict[str, Any]:
    result = user_auth_adapter.change_password(
        principal.access_token,
        current_password,
        new_password,
    )
    return {
        "changed": bool(result.get("changed")),
        "other_sessions_ended": bool(result.get("other_sessions_ended")),
    }


def forgot_password(email: str) -> bool:
    normalized = _normal_email(email)
    result = user_auth_adapter.start_reset(normalized)
    token = result.get("token")
    if token:
        notifications_service.notify_password_reset(
            result["customer_id"],
            result["user_id"],
            result["email"],
            token,
        )
    return True


def reset_password(token: str, new_password: str) -> bool:
    clean_token = repo.require_text(token, "token")
    user_auth_adapter.finish_reset(clean_token, new_password)
    return True


def me(principal: Principal) -> dict[str, Any]:
    return {
        "user_id": principal.user_id,
        "customer_id": principal.customer_id,
        "email": principal.email,
        "name": principal.name,
        "role": principal.role,
    }


def create_user(principal: Principal, email: str, name: str, password: str, role: str) -> dict[str, Any]:
    auth.require_owner(principal)
    if role not in policy.ROLES:
        raise unprocessable(f"role must be one of {', '.join(policy.ROLES)}", field="role")
    normalized_email = _normal_email(email)
    clean_name = repo.require_text(name, "name")
    user_auth_adapter.check_password_rule(password, field="password")
    _ensure_email_free(normalized_email)
    customer_id = principal.customer_id
    person = user_auth_adapter.register_in_customer(customer_id, normalized_email, password, clean_name, role)
    rbac_adapter.add_member(customer_id, person["id"], role, asked_by=principal.user_id)
    notifications_service.enable_for_new_user(customer_id, person["id"], normalized_email)
    return _person_response(person, customer_id)


def list_users(principal: Principal, limit: int, offset: int) -> dict[str, Any]:
    auth.require_owner(principal)
    result = user_auth_adapter.list_people(principal.customer_id, limit, offset)
    users = [
        {
            "user_id": person["id"],
            "customer_id": person.get("customer"),
            "email": person["email"],
            "name": person["name"],
            "role": person["role"],
            "blocked": bool(person.get("blocked")),
        }
        for person in result.get("people") or []
    ]
    return {"users": users, "total": int(result.get("total") or 0), "limit": limit, "offset": offset}


def _target_in_customer(principal: Principal, user_id: str) -> dict[str, Any]:
    target = user_auth_adapter.person_by_id(user_id)
    if target is None or target.get("customer") != principal.customer_id:
        raise not_found("User not found")
    return target


def change_role(principal: Principal, user_id: str, role: str) -> dict[str, Any]:
    target = _target_in_customer(principal, user_id)
    auth.require_owner(principal)
    if role not in policy.ROLES:
        raise unprocessable(f"role must be one of {', '.join(policy.ROLES)}", field="role")
    rbac_adapter.change_member(principal.customer_id, target["id"], role, asked_by=principal.user_id)
    person = user_auth_adapter.set_role(target["id"], role, principal.customer_id)
    return {"user_id": target["id"], "role": person.get("role") or role}


def close_account(principal: Principal, user_id: str) -> dict[str, Any]:
    target = _target_in_customer(principal, user_id)
    auth.require_owner(principal)
    if target.get("role") == "owner":
        owners = rbac_adapter.active_owners(principal.customer_id)
        if len(owners) <= 1:
            raise conflict("The last owner cannot be closed: the customer must keep an administrator")
    person = user_auth_adapter.block_account(target["id"], principal.customer_id)
    return {"user_id": target["id"], "blocked": bool(person.get("blocked"))}


def open_customer(
    principal: Principal,
    name: str,
    admin_email: str,
    admin_name: str,
    admin_password: str,
) -> dict[str, Any]:
    if not auth.is_installation_admin(principal):
        raise forbidden("Only the installation administrator named by PLATFORM_ADMIN_EMAIL can open a customer")
    clean_name = repo.require_text(name, "name")
    normalized_email = _normal_email(admin_email)
    clean_admin_name = repo.require_text(admin_name, "admin_name")
    user_auth_adapter.check_password_rule(admin_password, field="admin_password")
    _ensure_email_free(normalized_email)
    customer_id = repo.new_id()
    person = user_auth_adapter.register_in_customer(
        customer_id,
        normalized_email,
        admin_password,
        clean_admin_name,
        "owner",
    )
    rbac_adapter.create_customer(customer_id, person["id"], clean_name)
    notifications_service.enable_for_new_user(customer_id, person["id"], normalized_email)
    return {
        "customer_id": customer_id,
        "admin_user_id": person["id"],
        "name": clean_name,
        "admin_email": normalized_email,
    }
