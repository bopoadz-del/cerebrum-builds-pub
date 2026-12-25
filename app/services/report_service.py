"""Monthly owner report: one owner's own records, PDF and Excel, queued-first e-mail."""
from __future__ import annotations

import base64
from decimal import Decimal
from typing import Any

from app import schema
from app.documents import report_form
from app.errors import ApiError, text_value
from app.money import business_today, parse_period, require_currency
from app.audit_helpers import log_event
from app.adapters import cover_adapter, database_adapter as db, document_adapter, notification_adapter
from app.adapters import budget_compare_adapter
from app.services import alert_service, owner_scope


def _get_report(conn, tenant_id: str, report_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.reports.select().where(schema.reports.c.tenant_id == tenant_id, schema.reports.c.id == report_id)))
    if row is None:
        raise ApiError(404, "report not found")
    return row


def _report_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "report_id": row["id"],
        "owner_id": row["owner_id"],
        "period": row["period"],
        "pdf_file_id": row.get("pdf_file_id"),
        "xlsx_file_id": row.get("xlsx_file_id"),
        "status": row["status"],
        "email_status": row["email_status"],
    }


def create(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    for f in ("owner_id", "period", "idempotency_key"):
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    owner_id = text_value(data, "owner_id")
    period = text_value(data, "period")
    parse_period(period)
    key = text_value(data, "idempotency_key")
    currency = require_currency()

    def fn(conn):
        owner = db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant, schema.owners.c.id == owner_id)))
        if owner is None:
            raise ApiError(404, "owner not found")
        buildings = db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.owner_id == owner_id).order_by(schema.buildings.c.code)))
        codes = {b["code"] for b in buildings}
        code_by_id = {b["id"]: b["code"] for b in buildings}
        work_orders = db.rows(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.owner_id == owner_id).order_by(schema.work_orders.c.reported_on)))
        users = {u["id"]: u["name"] for u in db.rows(conn.execute(schema.user_profiles.select().where(schema.user_profiles.c.tenant_id == tenant)))}
        contractors = {c["id"]: c for c in db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant)))}
        wo_rows = []
        open_count = 0
        for w in work_orders:
            if w["status"] not in ("closed", "cancelled"):
                open_count += 1
            assigned_to = None
            if w.get("assigned_contractor_id"):
                assigned_to = contractors.get(w["assigned_contractor_id"], {}).get("name")
            elif w.get("assigned_user_id"):
                assigned_to = users.get(w["assigned_user_id"])
            wo_rows.append({
                "work_order_no": w["work_order_no"], "building_code": code_by_id.get(w["building_id"]),
                "title": w["title"], "priority": w["priority"], "status": w["status"],
                "reported_on": w["reported_on"], "assigned_to": assigned_to,
            })
        cmp = budget_compare_adapter.compare(conn, tenant, period, owner_codes=codes)
        invoices = db.rows(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant, schema.invoices.c.owner_id == owner_id).order_by(schema.invoices.c.created_at)))
        inv_rows = [
            {"invoice_no": i["invoice_no"], "status": i["status"], "subtotal": Decimal(i["subtotal"]),
             "vat": Decimal(i["vat"]), "total": Decimal(i["total"]), "currency": i["currency"]}
            for i in invoices
        ]
        inv_subtotal = sum((i["subtotal"] for i in inv_rows if i["currency"] == currency), Decimal("0"))
        inv_vat = sum((i["vat"] for i in inv_rows if i["currency"] == currency), Decimal("0"))
        inv_total = sum((i["total"] for i in inv_rows if i["currency"] == currency), Decimal("0"))
        # Stock issued to this owner's work orders only.
        wo_ids = [w["id"] for w in work_orders]
        stock_rows = []
        if wo_ids:
            parts = {p["id"]: p for p in db.rows(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant)))}
            stores = {s["id"]: s for s in db.rows(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant)))}
            movements = db.rows(conn.execute(schema.stock_movements.select().where(schema.stock_movements.c.tenant_id == tenant, schema.stock_movements.c.work_order_id.in_(wo_ids)).order_by(schema.stock_movements.c.created_at)))
            wo_numbers = {w["id"]: w["work_order_no"] for w in work_orders}
            for m in movements:
                if m["kind"] not in ("issue",):
                    continue
                stock_rows.append({
                    "part_name": parts.get(m["part_id"], {}).get("name"),
                    "store_name": stores.get(m["store_id"], {}).get("name"),
                    "quantity": abs(int(m["quantity"])),
                    "work_order_no": wo_numbers.get(m["work_order_id"]),
                    "created_at": m["created_at"],
                })
        # Current covers of contractors who have work on this owner's buildings.
        contractor_ids = {w["assigned_contractor_id"] for w in work_orders if w.get("assigned_contractor_id")}
        cover_rows = []
        for cid in sorted(contractor_ids):
            contractor = contractors.get(cid)
            if not contractor:
                continue
            for cover in cover_adapter.list_covers(conn, tenant, cid):
                cover_rows.append({
                    "contractor_name": contractor["name"], "kind": cover["kind"],
                    "number": cover["number"], "valid_to": cover["valid_to"],
                    "status": cover_adapter.cover_status(cover, business_today()),
                })
        budget_rows = cmp["lines"]
        budget_total = Decimal(str(cmp["budget_total"]))
        actual_total = Decimal(str(cmp["actual_total"]))
        has_financial = bool(budget_rows or cmp["unallocated"] or budget_total or actual_total)
        has_invoices = bool(inv_rows)
        summary = [
            ["Buildings", len(buildings)],
            ["Work orders", len(work_orders)],
            ["Work orders still open", open_count],
            ["Budget total (" + currency + ")", float(budget_total) if has_financial else None],
            ["Actual cost (" + currency + ")", float(actual_total) if has_financial else None],
            ["Invoiced subtotal (" + currency + ")", float(inv_subtotal) if has_invoices else None],
            ["VAT held apart (" + currency + ")", float(inv_vat) if has_invoices else None],
            ["Invoiced total (" + currency + ")", float(inv_total) if has_invoices else None],
        ]
        report_data = {
            "currency": currency,
            "summary": summary,
            "buildings": buildings,
            "work_orders": wo_rows,
            "budget_vs_actual": budget_rows,
            "invoices": inv_rows,
            "stock_issued": stock_rows,
            "covers": cover_rows,
        }
        form = report_form(owner, period, report_data, generated_by=user["name"])
        report_id = db.new_id("report")
        files = document_adapter.create_files(
            conn, tenant, form, resource_type="report", resource_id=report_id,
            owner_id=owner_id, uploaded_by=user["id"],
        )
        now = db.now_iso()
        conn.execute(schema.reports.insert().values(
            id=report_id, tenant_id=tenant, owner_id=owner_id, period=period,
            pdf_file_id=files["pdf_file_id"], xlsx_file_id=files["xlsx_file_id"],
            status="ready", email_status="queued", email_error=None,
            created_at=now, created_by=user["id"],
        ))
        attachments = []
        for fid in (files["pdf_file_id"], files["xlsx_file_id"]):
            from app.adapters import file_storage_adapter as storage
            frow = storage.get_file(conn, tenant, fid)
            if frow:
                attachments.append({
                    "filename": frow["filename"],
                    "content_type": frow.get("content_type") or "application/octet-stream",
                    "content_base64": base64.b64encode(storage.read_bytes(frow)).decode("ascii"),
                })
        alert_service.queue_to_owner(
            conn, tenant, owner_id, kind="monthly_report_ready",
            subject=f"Monthly owner report for {period}",
            body=(
                f"Monthly report for {owner['name']} covering {period} is attached as PDF and Excel. "
                "Figures not held in the product's records are shown as a dash."
            ),
            dedupe_key=f"monthly_report_ready:{report_id}",
            attachments=attachments,
        )
        return {
            "report_id": report_id, "owner_id": owner_id, "period": period,
            "pdf_file_id": files["pdf_file_id"], "xlsx_file_id": files["xlsx_file_id"],
            "status": "ready", "email_status": "queued",
            "message": "monthly report written as PDF and Excel; e-mail queued to the owner's held address",
        }

    resp, created = db.idempotent_tx(tenant, "POST /reports", key, fn)
    if created:
        log_event(tenant, user["id"], "report.create", "report", resp["report_id"], after=resp, category="create")
        # Try delivery once now but never resend a sent notice.
        with db.connect() as conn:
            notification = db.first(
                conn.execute(
                    schema.notifications.select()
                    .where(
                        schema.notifications.c.tenant_id == tenant,
                        schema.notifications.c.owner_id == resp["owner_id"],
                        schema.notifications.c.kind == "monthly_report_ready",
                        schema.notifications.c.dedupe_key.like(f"monthly_report_ready:{resp['report_id']}%"),
                        schema.notifications.c.sent.is_(False),
                    )
                    .order_by(schema.notifications.c.created_at.desc())
                )
            )
        email_status = "queued"
        email_error = None
        if notification:
            delivered = notification_adapter.send_one(notification["id"], tenant)
            if delivered:
                email_status = delivered["status"]
                email_error = delivered.get("error") or None
                with db.transaction() as conn:
                    conn.execute(schema.reports.update().where(schema.reports.c.id == resp["report_id"]).values(
                        email_status=email_status, email_error=email_error,
                    ))
        resp["email_status"] = email_status
        resp["message"] = (
            "monthly report written as PDF and Excel; e-mail " + email_status + " to the owner's held address"
        )
        try:
            with db.transaction() as conn:
                conn.execute(
                    schema.idempotency_keys.update()
                    .where(
                        schema.idempotency_keys.c.tenant_id == tenant,
                        schema.idempotency_keys.c.scope == "POST /reports",
                        schema.idempotency_keys.c.key == key,
                    )
                    .values(response_json=db.json_dumps(resp))
                )
        except Exception:  # noqa: BLE001
            pass
    return resp


def list_for_user(conn, user: dict[str, Any]) -> list[dict[str, Any]]:
    return [_report_public(r) for r in owner_scope.visible_reports(conn, user["tenant_id"], user)]


def read(conn, user: dict[str, Any], report_id: str) -> dict[str, Any]:
    row = owner_scope.report_visible(conn, user["tenant_id"], user, report_id)
    if row is None:
        raise ApiError(404, "report not found")
    out = _report_public(row)
    out["message"] = "monthly report"
    return out
