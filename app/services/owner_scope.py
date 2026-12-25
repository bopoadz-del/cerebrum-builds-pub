"""Tenant, owner-company and contractor-company scope for every query and record."""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_

from app import schema
from app.errors import ApiError
from app.adapters import database_adapter as db


def is_office_or_reporting(user: dict[str, Any]) -> bool:
    return user.get("role") in ("office_manager", "reporting_manager")


def other_office_manager_exists(conn, tenant_id: str, exclude_user_id: str) -> bool:
    row = db.first(
        conn.execute(
            schema.user_profiles.select().where(
                schema.user_profiles.c.tenant_id == tenant_id,
                schema.user_profiles.c.role == "office_manager",
                schema.user_profiles.c.blocked.is_(False),
                schema.user_profiles.c.id != exclude_user_id,
            )
        )
    )
    return row is not None


def guard_self_approval(conn, tenant_id: str, actor: dict[str, Any], owner_id: str | None, action_label: str) -> dict[str, Any]:
    """One-and-same-person guard for verifying, closing, issuing and approving.

    Nobody approves what is their own while another office_manager may do it;
    where there is nobody else the act is done and the audit payload records that
    it was one and the same person.
    """
    if not owner_id or owner_id != actor.get("id"):
        return {"producer_id": owner_id, "same_person": False}
    if actor.get("role") != "office_manager":
        return {"producer_id": owner_id, "same_person": False}
    if other_office_manager_exists(conn, tenant_id, actor["id"]):
        raise ApiError(
            409,
            f"this record is your own and another office_manager is available to {action_label} it; that person must {action_label} it",
            field="approved_by",
        )
    return {
        "producer_id": owner_id,
        "same_person": True,
        "note": f"one and the same person: no other office_manager is available to {action_label} it",
    }


def owner_codes(conn, tenant_id: str, owner_id: str) -> set[str]:
    rows = db.rows(
        conn.execute(
            schema.buildings.select().where(
                schema.buildings.c.tenant_id == tenant_id,
                schema.buildings.c.owner_id == owner_id,
            )
        )
    )
    return {r["code"] for r in rows}


def assigned_work_orders_for(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    stmt = schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id)
    if user.get("role") == "technician":
        stmt = stmt.where(schema.work_orders.c.assigned_user_id == user["id"])
    elif user.get("role") == "contractor":
        stmt = stmt.where(schema.work_orders.c.assigned_contractor_id == user.get("contractor_id"))
    else:
        return []
    return db.rows(conn.execute(stmt))


def owner_ids_for_contractor(conn, tenant_id: str, contractor_id: str) -> set[str]:
    rows = db.rows(
        conn.execute(
            schema.work_orders.select().where(
                schema.work_orders.c.tenant_id == tenant_id,
                schema.work_orders.c.assigned_contractor_id == contractor_id,
            )
        )
    )
    return {r["owner_id"] for r in rows if r.get("owner_id")}


def contractor_ids_for_owner(conn, tenant_id: str, owner_id: str) -> set[str]:
    rows = db.rows(
        conn.execute(
            schema.work_orders.select().where(
                schema.work_orders.c.tenant_id == tenant_id,
                schema.work_orders.c.owner_id == owner_id,
            )
        )
    )
    return {r["assigned_contractor_id"] for r in rows if r.get("assigned_contractor_id")}


def building_ids_for_assignee(conn, tenant_id: str, user: dict[str, Any]) -> set[str]:
    return {w["building_id"] for w in assigned_work_orders_for(conn, tenant_id, user)}


def visible_owners(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    all_owners = db.rows(
        conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant_id, schema.owners.c.active.is_(True)).order_by(schema.owners.c.name))
    )
    if is_office_or_reporting(user):
        return all_owners
    if user.get("role") == "owner":
        return [o for o in all_owners if o["id"] == user.get("owner_id")]
    if user.get("role") == "technician":
        ids = {w["owner_id"] for w in assigned_work_orders_for(conn, tenant_id, user)}
        return [o for o in all_owners if o["id"] in ids]
    if user.get("role") == "contractor":
        ids = owner_ids_for_contractor(conn, tenant_id, user.get("contractor_id"))
        return [o for o in all_owners if o["id"] in ids]
    return []


def owner_visible(conn, tenant_id: str, user: dict[str, Any], owner_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.owners.select().where(schema.owners.c.tenant_id == tenant_id, schema.owners.c.id == owner_id)
        )
    )
    if row is None:
        return None
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner":
        return row if row["id"] == user.get("owner_id") else None
    if user.get("role") == "technician":
        ids = {w["owner_id"] for w in assigned_work_orders_for(conn, tenant_id, user)}
        return row if row["id"] in ids else None
    if user.get("role") == "contractor":
        ids = owner_ids_for_contractor(conn, tenant_id, user.get("contractor_id"))
        return row if row["id"] in ids else None
    return None


def require_owner(conn, tenant_id: str, user: dict[str, Any], owner_id: str) -> dict[str, Any]:
    row = owner_visible(conn, tenant_id, user, owner_id)
    if row is None:
        raise ApiError(404, "owner not found")
    return row


def visible_contractors(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    all_rows = db.rows(
        conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant_id, schema.contractors.c.active.is_(True)).order_by(schema.contractors.c.name))
    )
    if is_office_or_reporting(user):
        return all_rows
    if user.get("role") == "contractor":
        return [r for r in all_rows if r["id"] == user.get("contractor_id")]
    if user.get("role") == "owner":
        ids = contractor_ids_for_owner(conn, tenant_id, user.get("owner_id"))
        return [r for r in all_rows if r["id"] in ids]
    if user.get("role") == "technician":
        rows = assigned_work_orders_for(conn, tenant_id, user)
        ids = {w["assigned_contractor_id"] for w in rows if w.get("assigned_contractor_id")}
        return [r for r in all_rows if r["id"] in ids]
    return []


def contractor_visible(conn, tenant_id: str, user: dict[str, Any], contractor_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.contractors.select().where(
                schema.contractors.c.tenant_id == tenant_id,
                schema.contractors.c.id == contractor_id,
            )
        )
    )
    if row is None:
        return None
    if user.get("role") in ("office_manager", "reporting_manager"):
        return row
    if user.get("role") == "contractor":
        return row if row["id"] == user.get("contractor_id") else None
    for visible in visible_contractors(conn, tenant_id, user):
        if visible["id"] == contractor_id:
            return row
    return None


def require_contractor(conn, tenant_id: str, user: dict[str, Any], contractor_id: str) -> dict[str, Any]:
    row = contractor_visible(conn, tenant_id, user, contractor_id)
    if row is None:
        raise ApiError(404, "contractor not found")
    return row


def visible_buildings(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    all_rows = db.rows(
        conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id, schema.buildings.c.active.is_(True)).order_by(schema.buildings.c.code))
    )
    if is_office_or_reporting(user):
        return all_rows
    if user.get("role") == "owner":
        return [b for b in all_rows if b["owner_id"] == user.get("owner_id")]
    if user.get("role") in ("technician", "contractor"):
        ids = building_ids_for_assignee(conn, tenant_id, user)
        return [b for b in all_rows if b["id"] in ids]
    return []


def building_visible(conn, tenant_id: str, user: dict[str, Any], building_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.buildings.select().where(
                schema.buildings.c.tenant_id == tenant_id,
                schema.buildings.c.id == building_id,
            )
        )
    )
    if row is None:
        return None
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner":
        return row if row["owner_id"] == user.get("owner_id") else None
    if user.get("role") in ("technician", "contractor"):
        return row if row["id"] in building_ids_for_assignee(conn, tenant_id, user) else None
    return None


def require_building(conn, tenant_id: str, user: dict[str, Any], building_id: str) -> dict[str, Any]:
    row = building_visible(conn, tenant_id, user, building_id)
    if row is None:
        raise ApiError(404, "building not found")
    return row


def require_building_office(conn, tenant_id: str, building_id: str) -> dict[str, Any]:
    row = db.first(
        conn.execute(
            schema.buildings.select().where(
                schema.buildings.c.tenant_id == tenant_id,
                schema.buildings.c.id == building_id,
            )
        )
    )
    if row is None:
        raise ApiError(404, "building not found")
    return row


def work_order_visible(conn, tenant_id: str, user: dict[str, Any], work_order_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.work_orders.select().where(
                schema.work_orders.c.tenant_id == tenant_id,
                schema.work_orders.c.id == work_order_id,
            )
        )
    )
    if row is None:
        return None
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner":
        return row if row["owner_id"] == user.get("owner_id") else None
    if user.get("role") == "technician":
        return row if row["assigned_user_id"] == user["id"] else None
    if user.get("role") == "contractor":
        return row if row["assigned_contractor_id"] and row["assigned_contractor_id"] == user.get("contractor_id") else None
    return None


def require_work_order(conn, tenant_id: str, user: dict[str, Any], work_order_id: str) -> dict[str, Any]:
    row = work_order_visible(conn, tenant_id, user, work_order_id)
    if row is None:
        raise ApiError(404, "work order not found")
    return row


def visible_work_orders(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    stmt = schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id).order_by(schema.work_orders.c.created_at.desc())
    if is_office_or_reporting(user):
        return db.rows(conn.execute(stmt))
    if user.get("role") == "owner":
        return db.rows(conn.execute(stmt.where(schema.work_orders.c.owner_id == user.get("owner_id"))))
    if user.get("role") == "technician":
        return db.rows(conn.execute(stmt.where(schema.work_orders.c.assigned_user_id == user["id"])))
    if user.get("role") == "contractor":
        return db.rows(conn.execute(stmt.where(schema.work_orders.c.assigned_contractor_id == user.get("contractor_id"))))
    return []


def invoice_visible(conn, tenant_id: str, user: dict[str, Any], invoice_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.invoices.select().where(
                schema.invoices.c.tenant_id == tenant_id,
                schema.invoices.c.id == invoice_id,
            )
        )
    )
    if row is None:
        return None
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner":
        return row if row["owner_id"] == user.get("owner_id") else None
    return None


def visible_invoices(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    stmt = schema.invoices.select().where(schema.invoices.c.tenant_id == tenant_id).order_by(schema.invoices.c.created_at.desc())
    if is_office_or_reporting(user):
        return db.rows(conn.execute(stmt))
    if user.get("role") == "owner":
        return db.rows(conn.execute(stmt.where(schema.invoices.c.owner_id == user.get("owner_id"))))
    return []


def report_visible(conn, tenant_id: str, user: dict[str, Any], report_id: str) -> dict[str, Any] | None:
    row = db.first(
        conn.execute(
            schema.reports.select().where(
                schema.reports.c.tenant_id == tenant_id,
                schema.reports.c.id == report_id,
            )
        )
    )
    if row is None:
        return None
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner":
        return row if row["owner_id"] == user.get("owner_id") else None
    return None


def visible_reports(conn, tenant_id: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    stmt = schema.reports.select().where(schema.reports.c.tenant_id == tenant_id).order_by(schema.reports.c.created_at.desc())
    if is_office_or_reporting(user):
        return db.rows(conn.execute(stmt))
    if user.get("role") == "owner":
        return db.rows(conn.execute(stmt.where(schema.reports.c.owner_id == user.get("owner_id"))))
    return []


def file_visible(conn, tenant_id: str, user: dict[str, Any], file_row: dict[str, Any]) -> bool:
    if file_row["tenant_id"] != tenant_id:
        return False
    if is_office_or_reporting(user):
        return True
    if user.get("role") == "owner":
        if file_row.get("owner_id") == user.get("owner_id"):
            return True
        if file_row.get("work_order_id"):
            wo = work_order_visible(conn, tenant_id, user, file_row["work_order_id"])
            return wo is not None
        if file_row.get("resource_type") == "report":
            rep = report_visible(conn, tenant_id, user, file_row.get("resource_id"))
            return rep is not None
        if file_row.get("resource_type") == "invoice":
            inv = invoice_visible(conn, tenant_id, user, file_row.get("resource_id"))
            return inv is not None
        return False
    if user.get("role") in ("technician", "contractor"):
        if file_row.get("work_order_id"):
            wo = work_order_visible(conn, tenant_id, user, file_row["work_order_id"])
            return wo is not None
        if user.get("role") == "contractor" and file_row.get("resource_type") == "contractor_cover":
            cover = db.first(
                conn.execute(
                    schema.contractor_covers.select().where(
                        schema.contractor_covers.c.tenant_id == tenant_id,
                        schema.contractor_covers.c.file_id == file_row["id"],
                    )
                )
            )
            return cover is not None and cover["contractor_id"] == user.get("contractor_id")
    return False


def redact_owner(row: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "owner" and row.get("id") == user.get("owner_id"):
        return row
    return {"id": row["id"], "name": row["name"], "active": bool(row.get("active"))}


def redact_contractor(row: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    if is_office_or_reporting(user):
        return row
    if user.get("role") == "contractor" and row.get("id") == user.get("contractor_id"):
        return row
    return {"id": row["id"], "name": row["name"], "active": bool(row.get("active"))}
