"""Owner invoices in AED with VAT on top of the whole price, credit notes and versioned documents."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.documents import invoice_form
from app.errors import ApiError, as_date, as_decimal, decimal_text, text_value
from app.money import half_up, require_currency, require_tax_rate
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.adapters import document_adapter
from app.services import alert_service, owner_scope


def _get_invoice(conn, tenant_id: str, invoice_id: str) -> dict[str, Any]:
    row = db.first(
        conn.execute(
            schema.invoices.select().where(
                schema.invoices.c.tenant_id == tenant_id,
                schema.invoices.c.id == invoice_id,
            )
        )
    )
    if row is None:
        raise ApiError(404, "invoice not found")
    return row


def _lines(conn, tenant_id: str, invoice_id: str) -> list[dict[str, Any]]:
    return db.rows(
        conn.execute(
            schema.invoice_lines.select()
            .where(schema.invoice_lines.c.tenant_id == tenant_id, schema.invoice_lines.c.invoice_id == invoice_id)
            .order_by(schema.invoice_lines.c.row_order)
        )
    )


def _owner(conn, tenant_id: str, owner_id: str) -> dict[str, Any] | None:
    return db.first(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant_id, schema.owners.c.id == owner_id)))


def _building(conn, tenant_id: str, building_id: str | None) -> dict[str, Any] | None:
    if not building_id:
        return None
    return db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id, schema.buildings.c.id == building_id)))


def _public(row: dict[str, Any], conn, *, detail: bool = False) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "invoice_no": row["invoice_no"],
        "owner_id": row["owner_id"],
        "building_id": row.get("building_id"),
        "period_start": row["period_start"],
        "period_end": row["period_end"],
        "subtotal": float(Decimal(row["subtotal"])),
        "vat": float(Decimal(row["vat"])),
        "total": float(Decimal(row["total"])),
        "currency": row["currency"],
        "status": row["status"],
        "credit_note_for": row.get("credit_note_for"),
        "document_version": int(row.get("document_version") or 0),
        "latest_pdf_file_id": row.get("latest_pdf_file_id"),
    }
    if detail:
        out["lines"] = [
            {"line_description": l["line_description"], "line_amount": float(Decimal(l["line_amount"])), "row_order": l["row_order"]}
            for l in _lines(conn, row["tenant_id"], row["id"])
        ]
    return out


def _invoice_tax_rate(invoice: dict[str, Any]) -> Decimal:
    stored = invoice.get("tax_rate")
    if stored not in (None, ""):
        return Decimal(str(stored))
    return require_tax_rate()


def _make_docs(conn, tenant_id: str, invoice: dict[str, Any], lines: list[dict[str, Any]], *, status: str, version: int, uploaded_by: str, credit_note_no: str | None = None, original_invoice_no: str | None = None) -> dict[str, Any]:
    inv_for_form = {**invoice, "status": status}
    form = invoice_form(
        inv_for_form, lines, _owner(conn, tenant_id, invoice["owner_id"]),
        _building(conn, tenant_id, invoice.get("building_id")),
        version=version, tax_rate=_invoice_tax_rate(invoice),
        credit_note_no=credit_note_no, original_invoice_no=original_invoice_no,
    )
    files = document_adapter.create_files(
        conn, tenant_id, form, resource_type="invoice", resource_id=invoice["id"],
        owner_id=invoice["owner_id"], uploaded_by=uploaded_by,
    )
    conn.execute(schema.invoice_versions.insert().values(
        id=db.new_id("invver"), tenant_id=tenant_id, invoice_id=invoice["id"], version=version,
        pdf_file_id=files["pdf_file_id"], xlsx_file_id=files["xlsx_file_id"],
        note=f"document version {version} ({status})", created_at=db.now_iso(), created_by=uploaded_by,
    ))
    conn.execute(
        schema.invoices.update().where(schema.invoices.c.id == invoice["id"]).values(
            document_version=version, latest_pdf_file_id=files["pdf_file_id"],
            latest_xlsx_file_id=files["xlsx_file_id"], updated_at=db.now_iso(),
        )
    )
    return files


def create(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    required = ["owner_id", "building_id", "invoice_no", "period_start", "period_end", "line_description", "line_amount", "idempotency_key"]
    for f in required:
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    owner_id = text_value(data, "owner_id")
    building_id = text_value(data, "building_id")
    invoice_no = text_value(data, "invoice_no")
    start = as_date(data.get("period_start"), "period_start")
    end = as_date(data.get("period_end"), "period_end")
    if end < start:
        raise ApiError(422, "period_end must not be before period_start", field="period_end")
    description = text_value(data, "line_description")
    amount = as_decimal(data.get("line_amount"), "line_amount", places=2, minimum=Decimal("0"))
    currency = require_currency()
    rate = require_tax_rate()
    subtotal = half_up(amount, 2)
    vat = half_up(subtotal * rate, 2)
    total = subtotal + vat
    key = text_value(data, "idempotency_key")

    def fn(conn):
        owner = _owner(conn, tenant, owner_id)
        if owner is None:
            raise ApiError(404, "owner not found")
        building = _building(conn, tenant, building_id)
        if building is None:
            raise ApiError(404, "building not found")
        if building["owner_id"] != owner_id:
            raise ApiError(422, "building_id does not belong to this owner", field="building_id")
        existing = db.first(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant, schema.invoices.c.invoice_no == invoice_no)))
        if existing:
            raise ApiError(422, "another invoice of this customer already has this invoice number", field="invoice_no")
        invoice_id = db.new_id("inv")
        now = db.now_iso()
        conn.execute(schema.invoices.insert().values(
            id=invoice_id, tenant_id=tenant, owner_id=owner_id, building_id=building_id,
            invoice_no=invoice_no, period_start=start.isoformat(), period_end=end.isoformat(),
            status="draft", currency=currency, tax_rate=str(rate), subtotal=decimal_text(subtotal),
            vat=decimal_text(vat), total=decimal_text(total), credit_note_for=None,
            cancelled_reason=None, document_version=0, latest_pdf_file_id=None,
            latest_xlsx_file_id=None, issued_at=None, created_at=now, updated_at=now,
            created_by=user["id"],
        ))
        conn.execute(schema.invoice_lines.insert().values(
            id=db.new_id("invline"), tenant_id=tenant, invoice_id=invoice_id,
            line_description=description, line_amount=decimal_text(subtotal), row_order=1,
        ))
        return {
            "id": invoice_id, "invoice_no": invoice_no, "owner_id": owner_id,
            "building_id": building_id, "period_start": start.isoformat(),
            "period_end": end.isoformat(), "subtotal": float(subtotal),
            "vat": float(vat), "total": float(total), "currency": currency,
            "status": "draft", "message": "invoice created; VAT is held apart and this product records the amount only",
        }

    resp, created = db.idempotent_tx(tenant, "POST /invoices", key, fn)
    if created:
        log_event(tenant, user["id"], "invoice.create", "invoice", resp["id"], after=resp, category="create")
    return resp


def list_for_user(conn, user: dict[str, Any]) -> list[dict[str, Any]]:
    return [_public(r, conn) for r in owner_scope.visible_invoices(conn, user["tenant_id"], user)]


def read(conn, user: dict[str, Any], invoice_id: str) -> dict[str, Any]:
    row = owner_scope.invoice_visible(conn, user["tenant_id"], user, invoice_id)
    if row is None:
        raise ApiError(404, "invoice not found")
    out = _public(row, conn, detail=True)
    out.pop("period_start", None)
    out.pop("period_end", None)
    out["message"] = "invoice"
    return out


def issue(user: dict[str, Any], invoice_id: str) -> dict[str, Any]:
    tenant = user["tenant_id"]
    response = None
    with db.transaction() as conn:
        inv = _get_invoice(conn, tenant, invoice_id)
        if inv["status"] == "issued":
            response = {
                "invoice_id": invoice_id, "status": "issued",
                "pdf_file_id": inv.get("latest_pdf_file_id"),
                "xlsx_file_id": inv.get("latest_xlsx_file_id"),
                "document_version": int(inv.get("document_version") or 0),
                "message": "invoice is already issued",
                "_unchanged": True,
            }
        else:
            if inv["status"] in ("cancelled", "credit_note"):
                raise ApiError(409, f"a {inv['status']} invoice cannot be issued")
            approval = owner_scope.guard_self_approval(conn, tenant, user, inv.get("created_by"), "issue")
            lines = _lines(conn, tenant, invoice_id)
            version = int(inv.get("document_version") or 0) + 1
            files = _make_docs(conn, tenant, inv, lines, status="issued", version=version, uploaded_by=user["id"])
            now = db.now_iso()
            conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(
                status="issued", issued_at=now, updated_at=now,
            ))
            alert_service.queue_to_owner(
                conn, tenant, inv["owner_id"], kind="invoice_issued",
                subject=f"Invoice {inv['invoice_no']} issued",
                body=(
                    f"Invoice {inv['invoice_no']} for {inv['currency']} {inv['total']} "
                    f"(subtotal {inv['subtotal']} + VAT {inv['vat']}) is issued. Recorded only: the product does not move money."
                ),
            )
            response = {
                "invoice_id": invoice_id, "status": "issued",
                "pdf_file_id": files["pdf_file_id"], "xlsx_file_id": files["xlsx_file_id"],
                "document_version": version,
                "message": "invoice issued; the PDF and Excel documents were written. Recorded only: no money was moved."
                + ("; recorded as one and the same person: no other office_manager was available to issue it" if approval.get("same_person") else ""),
            }
            before = {"status": inv["status"]}
            after = {"status": "issued", "document_version": version, "total": inv["total"], "vat": inv["vat"], "approval": approval}
    assert response is not None
    if not response.pop("_unchanged", False):
        log_event(tenant, user["id"], "invoice.issue", "invoice", invoice_id, before=before, after=after, category="change")
    return response


def _unique_credit_no(conn, tenant_id: str, original_no: str) -> str:
    base = f"CN-{original_no}"
    candidate = base
    counter = 2
    while db.first(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant_id, schema.invoices.c.invoice_no == candidate))):
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def cancel(user: dict[str, Any], invoice_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    reason = text_value(data, "reason")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    response = None
    with db.transaction() as conn:
        inv = _get_invoice(conn, tenant, invoice_id)
        if inv["status"] == "cancelled":
            raise ApiError(409, "this invoice is already cancelled", extra={"invoice_id": invoice_id, "status": "cancelled"})
        if inv["status"] == "credit_note":
            raise ApiError(409, "a credit note cannot itself be cancelled")
        lines = _lines(conn, tenant, invoice_id)
        now = db.now_iso()
        cn_no = _unique_credit_no(conn, tenant, inv["invoice_no"])
        cn_id = db.new_id("inv")
        neg_subtotal = -Decimal(inv["subtotal"])
        neg_vat = -Decimal(inv["vat"])
        neg_total = -Decimal(inv["total"])
        conn.execute(schema.invoices.insert().values(
            id=cn_id, tenant_id=tenant, owner_id=inv["owner_id"], building_id=inv.get("building_id"),
            invoice_no=cn_no, period_start=inv["period_start"], period_end=inv["period_end"],
            status="credit_note", currency=inv["currency"], tax_rate=inv.get("tax_rate"), subtotal=decimal_text(neg_subtotal),
            vat=decimal_text(neg_vat), total=decimal_text(neg_total), credit_note_for=invoice_id,
            cancelled_reason=reason, document_version=0, latest_pdf_file_id=None,
            latest_xlsx_file_id=None, issued_at=now, created_at=now, updated_at=now, created_by=user["id"],
        ))
        conn.execute(schema.invoice_lines.insert().values(
            id=db.new_id("invline"), tenant_id=tenant, invoice_id=cn_id,
            line_description=f"Credit note for {inv['invoice_no']}: {reason}",
            line_amount=decimal_text(neg_subtotal), row_order=1,
        ))
        conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(
            status="cancelled", cancelled_reason=reason, updated_at=now,
        ))
        orig_updated = {**inv, "status": "cancelled"}
        orig_version = int(inv.get("document_version") or 0) + 1
        _make_docs(conn, tenant, orig_updated, lines, status="cancelled", version=orig_version, uploaded_by=user["id"], credit_note_no=cn_no)
        cn_row = _get_invoice(conn, tenant, cn_id)
        cn_lines = _lines(conn, tenant, cn_id)
        _make_docs(conn, tenant, cn_row, cn_lines, status="credit_note", version=1, uploaded_by=user["id"], original_invoice_no=inv["invoice_no"])
        alert_service.queue_to_owner(
            conn, tenant, inv["owner_id"], kind="invoice_cancelled",
            subject=f"Invoice {inv['invoice_no']} cancelled",
            body=(
                f"Invoice {inv['invoice_no']} was cancelled: {reason}. Credit note {cn_no} records VAT of "
                f"{inv['currency']} {inv['vat']} returned. Recorded only: the product does not move money."
            ),
        )
        response = {
            "invoice_id": invoice_id, "status": "cancelled", "credit_note_no": cn_no,
            "vat_credited": float(Decimal(inv["vat"])),
            "message": "invoice cancelled and credited; VAT was returned in the credit note. No money was moved.",
        }
        before = {"status": inv["status"], "vat": inv["vat"], "total": inv["total"]}
        after = {"status": "cancelled", "credit_note_no": cn_no, "vat_credited": float(Decimal(inv["vat"]))}
    assert response is not None
    log_event(tenant, user["id"], "invoice.cancel", "invoice", invoice_id, before=before, after=after, reason=reason, category="change")
    return response


def correct(user: dict[str, Any], invoice_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    field = text_value(data, "field_name")
    reason = text_value(data, "reason")
    allowed = ["invoice_no", "period_start", "period_end", "line_description", "line_amount", "owner_id", "building_id"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    if "new_value" not in data or data.get("new_value") is None:
        raise ApiError(422, "new_value is required", field="new_value")
    raw = data.get("new_value")
    with db.transaction() as conn:
        inv = _get_invoice(conn, tenant, invoice_id)
        lines = _lines(conn, tenant, invoice_id)
        if not lines:
            raise ApiError(404, "invoice line not found")
        line = lines[0]
        now = db.now_iso()
        old_value = ""
        new_value = ""
        if field == "invoice_no":
            new_value = str(raw).strip()
            if not new_value:
                raise ApiError(422, "new_value is required", field="new_value")
            other = db.first(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant, schema.invoices.c.invoice_no == new_value, schema.invoices.c.id != invoice_id)))
            if other:
                raise ApiError(422, "another invoice of this customer already has this invoice number", field="invoice_no")
            old_value = inv["invoice_no"]
            conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(invoice_no=new_value, updated_at=now))
        elif field in ("period_start", "period_end"):
            new_day = as_date(raw, "new_value")
            old_value = inv[field]
            new_value = new_day.isoformat()
            check_start = new_value if field == "period_start" else inv["period_start"]
            check_end = new_value if field == "period_end" else inv["period_end"]
            if check_end < check_start:
                raise ApiError(422, "period_end must not be before period_start", field="new_value")
            conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(**{field: new_value, "updated_at": now}))
        elif field == "line_description":
            new_value = str(raw).strip()
            if not new_value:
                raise ApiError(422, "new_value is required", field="new_value")
            old_value = line["line_description"]
            conn.execute(schema.invoice_lines.update().where(schema.invoice_lines.c.id == line["id"]).values(line_description=new_value))
        elif field == "owner_id":
            new_value = str(raw).strip()
            if not new_value:
                raise ApiError(422, "new_value is required", field="new_value")
            owner = _owner(conn, tenant, new_value)
            if owner is None:
                raise ApiError(404, "owner not found")
            if inv.get("building_id"):
                b = _building(conn, tenant, inv["building_id"])
                if b is not None and b["owner_id"] != new_value:
                    raise ApiError(422, "this invoice's building belongs to another owner; correct building_id first", field="new_value")
            old_value = inv["owner_id"]
            conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(owner_id=new_value, updated_at=now))
        elif field == "building_id":
            new_value = str(raw).strip()
            if not new_value:
                raise ApiError(422, "new_value is required", field="new_value")
            building = _building(conn, tenant, new_value)
            if building is None:
                raise ApiError(404, "building not found")
            old_value = inv.get("building_id") or ""
            # The corrected building carries its owner into every total, report and document the invoice counts in.
            conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(
                building_id=new_value, owner_id=building["owner_id"], updated_at=now,
            ))
        elif field == "line_amount":
            amount = as_decimal(raw, "new_value", places=2, minimum=Decimal("0"))
            old_value = line["line_amount"]
            new_value = decimal_text(amount)
            conn.execute(schema.invoice_lines.update().where(schema.invoice_lines.c.id == line["id"]).values(line_amount=new_value))
        fresh = _get_invoice(conn, tenant, invoice_id)
        fresh_lines = _lines(conn, tenant, invoice_id)
        subtotal = sum((Decimal(l["line_amount"]) for l in fresh_lines), Decimal("0"))
        subtotal = half_up(subtotal, 2)
        rate = _invoice_tax_rate(fresh)
        vat = half_up(subtotal * rate, 2)
        total = subtotal + vat
        conn.execute(schema.invoices.update().where(schema.invoices.c.id == invoice_id).values(
            subtotal=decimal_text(subtotal), vat=decimal_text(vat), total=decimal_text(total), updated_at=now,
        ))
        correction_id = db.new_id("corr")
        conn.execute(schema.correction_versions.insert().values(
            id=correction_id, tenant_id=tenant, resource_type="invoice", resource_id=invoice_id,
            field_name=field, old_value=str(old_value), new_value=str(new_value),
            reason=reason, corrected_by=user["id"], corrected_at=now,
        ))
        fresh = _get_invoice(conn, tenant, invoice_id)
        version = int(fresh.get("document_version") or 0)
        latest_pdf = fresh.get("latest_pdf_file_id")
        if fresh["status"] in ("issued", "cancelled", "credit_note"):
            version = version + 1
            files = _make_docs(conn, tenant, fresh, fresh_lines, status=fresh["status"], version=version, uploaded_by=user["id"])
            latest_pdf = files["pdf_file_id"]
            if fresh["status"] == "cancelled":
                linked = db.first(conn.execute(schema.invoices.select().where(schema.invoices.c.tenant_id == tenant, schema.invoices.c.credit_note_for == invoice_id)))
                if linked:
                    conn.execute(schema.invoices.update().where(schema.invoices.c.id == linked["id"]).values(
                        subtotal=decimal_text(-subtotal), vat=decimal_text(-vat), total=decimal_text(-total),
                        owner_id=fresh["owner_id"], building_id=fresh.get("building_id"), updated_at=now,
                    ))
                    cn_line = db.first(conn.execute(schema.invoice_lines.select().where(schema.invoice_lines.c.tenant_id == tenant, schema.invoice_lines.c.invoice_id == linked["id"])))
                    if cn_line:
                        conn.execute(schema.invoice_lines.update().where(schema.invoice_lines.c.id == cn_line["id"]).values(line_amount=decimal_text(-subtotal)))
                    cn_full = _get_invoice(conn, tenant, linked["id"])
                    cn_lines = _lines(conn, tenant, linked["id"])
                    _make_docs(conn, tenant, cn_full, cn_lines, status="credit_note", version=int(cn_full.get("document_version") or 0) + 1, uploaded_by=user["id"], original_invoice_no=fresh["invoice_no"])
        alert_service.queue_to_owner(
            conn, tenant, fresh["owner_id"], kind="correction_recorded",
            subject=f"Invoice {fresh['invoice_no']} corrected",
            body=(
                f"Invoice {fresh['invoice_no']} field {field} was corrected from {old_value!r} to {new_value!r}: {reason}. "
                f"New subtotal {fresh['currency']} {subtotal}, VAT {vat}, total {total}. Recorded only: no money moves."
            ),
        )
        response = {
            "correction_id": correction_id, "invoice_id": invoice_id, "field_name": field,
            "old_value": str(old_value), "new_value": str(new_value),
            "subtotal": float(subtotal), "vat": float(vat), "total": float(total),
            "document_version": version, "latest_pdf_file_id": latest_pdf,
            "message": ("issued invoice corrected by office_manager or reporting_manager; totals and latest-version documents were updated; old versions kept"
                        if fresh["status"] in ("issued", "cancelled", "credit_note")
                        else "invoice corrected; totals and latest-version documents were updated"),
        }
        before = {"field": field, "old_value": old_value, "subtotal": inv["subtotal"], "vat": inv["vat"], "total": inv["total"]}
        after = {"field": field, "new_value": new_value, "subtotal": float(subtotal), "vat": float(vat), "total": float(total), "document_version": version}
    log_event(tenant, user["id"], "invoice.correction", "invoice", invoice_id, before=before, after=after, reason=reason, category="correction")
    return response
