"""The product's role matrix and permission helpers."""
from __future__ import annotations

from app.errors import ApiError

ROLES = ("office_manager", "reporting_manager", "technician", "contractor", "owner")
OFFICE_ROLES = ("office_manager", "reporting_manager")
MANAGER_ROLES = ("office_manager", "reporting_manager")
LOCK_CORRECTOR_ROLES = ("office_manager", "reporting_manager")

# A readable matrix: action -> roles allowed
MATRIX = {
    "manage_tenant": ("office_manager",),
    "manage_users": ("office_manager",),
    "view_users": ("office_manager", "reporting_manager"),
    "manage_owners": ("office_manager",),
    "view_owners": ("office_manager", "reporting_manager", "owner"),
    "manage_buildings": ("office_manager",),
    "view_buildings": ("office_manager", "reporting_manager", "technician", "contractor", "owner"),
    "manage_contractors": ("office_manager",),
    "view_contractors": ("office_manager", "reporting_manager", "contractor", "owner"),
    "manage_covers": ("office_manager",),
    "view_covers": ("office_manager", "reporting_manager", "contractor"),
    "manage_work_orders": ("office_manager",),
    "move_work_order": ("office_manager", "technician", "contractor"),
    "view_work_orders": ("office_manager", "reporting_manager", "technician", "contractor", "owner"),
    "manage_stock": ("office_manager",),
    "view_stock": ("office_manager", "reporting_manager", "technician", "contractor", "owner"),
    "manage_imports": ("office_manager",),
    "view_budgets": ("office_manager", "reporting_manager", "owner"),
    "manage_invoices": ("office_manager",),
    "view_invoices": ("office_manager", "reporting_manager", "owner"),
    "manage_reports": ("office_manager", "reporting_manager"),
    "view_reports": ("office_manager", "reporting_manager", "owner"),
    "manage_alerts": ("office_manager", "reporting_manager"),
    "ask_qa": ("office_manager", "reporting_manager"),
    "view_audit": ("office_manager", "reporting_manager", "owner"),
    "correct_locked": LOCK_CORRECTOR_ROLES,
    "correct_open": ("office_manager",),
    "lock_budget": ("office_manager", "reporting_manager"),
}


def has_role(user: dict, *roles: str) -> bool:
    return user.get("role") in roles


def require_role(user: dict, *roles: str, field: str | None = None) -> None:
    if user.get("role") not in roles:
        raise ApiError(403, f"this action needs one of these roles: {', '.join(roles)}", field=field)


def require_action(user: dict, action: str) -> None:
    allowed = MATRIX.get(action)
    if not allowed:
        raise ApiError(403, "the action is not permitted")
    require_role(user, *allowed)


def can_correct_locked(user: dict) -> bool:
    return user.get("role") in LOCK_CORRECTOR_ROLES


def is_office(user: dict) -> bool:
    return user.get("role") in OFFICE_ROLES


def is_manager(user: dict) -> bool:
    return user.get("role") in MANAGER_ROLES


def check_role_grant(actor: dict, target_role: str) -> None:
    if target_role not in ROLES:
        raise ApiError(422, f"role must be one of: {', '.join(ROLES)}", field="role")
    privileged = {"office_manager", "reporting_manager"}
    if target_role in privileged and actor.get("role") != "office_manager":
        raise ApiError(403, "only an office manager may grant a privileged role")


def check_budget_approval(actor: dict, drafter_id: str) -> None:
    if actor.get("role") not in ("office_manager", "reporting_manager"):
        raise ApiError(403, "only a manager may lock a budget")
    if actor.get("id") == drafter_id:
        raise ApiError(409, "a budget must be locked by somebody other than the person who drafted it", field="approved_by")
