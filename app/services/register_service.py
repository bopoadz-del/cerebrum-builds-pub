"""The signed-in person's own work register, customer-scoped and role-narrowed."""

from __future__ import annotations

from typing import Any

from app.core import roles
from app.core.auth import Principal, require_permission
from app.db import repo
from app.services import cylinders_service, inspections_service, nonconformances_service, pours_service, removals_service


def my_work(principal: Principal) -> dict[str, Any]:
    require_permission(principal, roles.REGISTER_VIEW)
    repo.ensure_ready()
    customer_id = principal.customer_id
    pours = repo.customer_rows("pours", customer_id, order=["-created_at", "-id"])
    inspections = repo.customer_rows("inspections", customer_id, order=["-raised_at", "-id"])
    removals = repo.customer_rows("removal_requests", customer_id, order=["-requested_at", "-id"])
    cylinder_sets = repo.customer_rows("cylinder_sets", customer_id, order=["-created_at", "-id"])
    ncrs = repo.customer_rows("non_conformances", customer_id, order=["-raised_at", "-id"])

    role = principal.role
    if role == "owner":
        pass
    elif role == "site_engineer":
        pours = [row for row in pours if row.get("created_by") == principal.user_id]
        inspections = [row for row in inspections if row.get("raised_by") == principal.user_id]
        removals = [row for row in removals if row.get("requested_by") == principal.user_id]
        cylinder_sets = [row for row in cylinder_sets if row.get("created_by") == principal.user_id]
        ncrs = [row for row in ncrs if row.get("raised_by") == principal.user_id]
    elif role == "inspector":
        pours = []
        inspections = [
            row
            for row in inspections
            if row.get("status") == "open" and row.get("raised_by") != principal.user_id
        ]
        removals = []
        cylinder_sets = []
        ncrs = []
    elif role == "quality_manager":
        pours = []
        inspections = []
        removals = []
        cylinder_sets = []
        ncrs = [
            row
            for row in ncrs
            if row.get("status") in ("open", "reapproval_required")
            and row.get("raised_by") != principal.user_id
        ]
    else:
        pours = []
        inspections = []
        removals = []
        cylinder_sets = []
        ncrs = []

    return {
        "role": role,
        "pours": [pours_service._serialize_summary(row) for row in pours],
        "inspections": [inspections_service._serialize(row) for row in inspections],
        "removals": [removals_service._serialize(row) for row in removals],
        "cylinder_sets": [cylinders_service._set_summary(customer_id, row) for row in cylinder_sets],
        "non_conformances": [nonconformances_service._serialize(row) for row in ncrs],
    }
