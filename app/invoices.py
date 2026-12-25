"""Invoice routes: raise from a returned booking, read, list, cancel and credit.

Pricing: an accepted contract of the same tenant, machine and renter covering the departure
date supplies its snapshot rate and basis. If only a proposed contract covers it the invoice
is refused until the renter accepts it. Otherwise the rate in force for the machine class on
the departure date applies, and pricing is refused when none is in force. Line basis: hourly
= rental hours x hourly rate; daily = max(1, ceil(hours/24)) x daily rate; weekly =
max(1, ceil(hours/168)) x weekly rate. Subtotal and GST are computed by formula_executor on
exact decimals; GST comes from PLATFORM_TAX_RATE and is shown apart from the subtotal on the
invoice, the credit note and the PDF. invoice_number is unique per tenant. Cancelling is
refused while net payments exist; refund recorded payments against a credit note first,
then cancel. Cancel credits only the remainder not already credited, linked to the original.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_CEILING
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, formula, money, notifications, rates, scope, timeutil, validation, workflows
from .errors import ProductError, conflict, field_error, not_found
from .money import D, num, q2
from .payments import invoice_balance_summary, invoice_state
from .scope import Viewer, require_owner
from .timeutil import now_iso, parse_date

router = APIRouter()

INVOICE_STATUSES = ("issued", "partially_paid", "paid", "credited", "cancelled")


def line_quantity_for(basis: str, rental_hours: Decimal) -> Decimal:
    hours = q2(rental_hours)
    if basis == "hourly":
        return hours
    if basis == "daily":
        days = (hours / Decimal(24)).to_integral_value(rounding=ROUND_CEILING)
        return Decimal(max(1, int(days)))
    if basis == "weekly":
        weeks = (hours / Decimal(168)).to_integral_value(rounding=ROUND_CEILING)
        return Decimal(max(1, int(weeks)))
    raise field_error("rate_basis", "rate_basis must be hourly, daily or weekly")


def _unit_rate_for(basis: str, source: dict[str, Any]) -> Decimal:
    if basis == "hourly":
        return q2(source["hourly_rate"])
    if basis == "daily":
        return q2(source["daily_rate"])
    if basis == "weekly":
        return q2(source["weekly_rate"])
    raise field_error("rate_basis", "rate_basis must be hourly, daily or weekly")


def invoice_reply(tdb: db.TenantDB, invoice: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    figures = invoice_balance_summary(tdb, invoice)
    out = {
        "id": invoice["id"], "invoice_number": invoice["invoice_number"], "booking_id": invoice["booking_id"],
        "renter_id": invoice["renter_id"], "machine_id": invoice["machine_id"],
        "rate_basis": invoice["rate_basis"], "line_quantity": float(invoice["line_quantity"]),
        "line_unit_rate": num(invoice["line_unit_rate"]),
        "hire_subtotal": num(invoice["hire_subtotal"]), "gst_amount": num(invoice["gst_amount"]),
        "total_amount": num(invoice["total_amount"]), "amount_paid": num(figures["net_paid"]),
        "balance": num(figures["balance"]), "status": figures["status"], "issued_at": invoice["issued_at"],
    }
    if full:
        out.update({
            "rate_source": invoice["rate_source"], "line_description": invoice["line_description"],
        })
    return out


def invoice_snapshot(tdb: db.TenantDB, invoice: dict[str, Any]) -> dict[str, Any]:
    """A compact state record carried on a 409 so the caller sees how the invoice stands now."""
    figures = invoice_balance_summary(tdb, invoice)
    return {
        "id": invoice["id"], "invoice_number": invoice["invoice_number"], "status": figures["status"],
        "gst_amount": num(invoice["gst_amount"]), "total_amount": num(figures["total_amount"]),
        "amount_paid": num(figures["net_paid"]), "credits_total": num(figures["credits_total"]),
        "balance": num(figures["balance"]),
    }


def next_credit_number(tdb: db.TenantDB, base: str) -> str:
    candidate = base
    n = 1
    while tdb.count("credit_notes", {"credit_number": candidate}) > 0:
        n += 1
        candidate = f"{base}-{n}"
    return candidate


def credit_note_reply(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "invoice_id": row["invoice_id"], "credit_number": row["credit_number"],
        "subtotal": num(row["subtotal"]), "gst_amount": num(row["gst_amount"]),
        "total_amount": num(row["total_amount"]), "reason": row.get("reason"),
        "source": row.get("source"), "created_at": row["created_at"],
    }


def _credit_totals(credits: list[dict[str, Any]]) -> tuple[Decimal, Decimal]:
    total = sum((q2(c["total_amount"]) for c in credits), Decimal("0.00"))
    gst = sum((q2(c["gst_amount"]) for c in credits), Decimal("0.00"))
    return q2(total), q2(gst)


def split_inclusive(total: Decimal, tax_rate: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Split an inclusive amount into subtotal and GST, the two adding to the amount."""
    total = q2(total)
    subtotal = q2(total / (Decimal("1") + tax_rate))
    gst = q2(total - subtotal)
    return subtotal, gst, total


@router.post("/invoices")
def create_invoice(request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "invoices.manage")
    validation.require_fields(body, ["invoice_number", "issue_date", "booking_id"])
    invoice_number = validation.need_str(body.get("invoice_number"), "invoice_number", max_len=80)
    issue_date = parse_date(body.get("issue_date"), "issue_date").isoformat()
    booking_id = validation.parse_id(body.get("booking_id"), "booking_id")
    line_description = validation.opt_str(body, "line_description", max_len=500)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route="POST /invoices", tenant_id=viewer.tenant_id,
                                 user_id=viewer.user_id, body={
                                     "invoice_number": invoice_number, "issue_date": issue_date,
                                     "booking_id": booking_id, "line_description": line_description,
                                 })
        hit = tdb.idempotent_hit(key)
        if hit:
            existing = tdb.get("invoices", int(hit["resource_id"]))
            raise conflict("this invoice was already raised once; the invoice stands as follows",
                           current_state=invoice_snapshot(tdb, existing) if existing else None)
        if tdb.count("invoices", {"invoice_number": invoice_number}) > 0:
            raise field_error("invoice_number", "another invoice already has this invoice number")
        booking = tdb.get("bookings", booking_id)
        if not booking:
            raise not_found("booking not found")
        if booking["status"] == "closed":
            raise conflict("a closed booking takes no new work; raise the invoice before closing the hire",
                           current_state={"id": booking_id, "status": "closed"})
        if booking["status"] != "returned":
            raise conflict("an invoice can only be raised from a returned booking",
                           current_state={"id": booking_id, "status": booking["status"]})
        if not booking.get("checked_out_at") or booking.get("rental_hours") is None:
            raise conflict("this booking has no departure/return record to price",
                           current_state={"id": booking_id, "status": booking["status"]})
        machine = tdb.get("machines", int(booking["machine_id"]))
        if not machine:
            raise conflict("the booking's machine is not in the register", current_state={"booking_id": booking_id})
        money.require_aud()
        tax_rate = money.tax_rate()
        rental_hours = q2(booking["rental_hours"])
        departure_date = timeutil.day_of(booking["checked_out_at"]).isoformat()
        accepted, proposed = workflows.contract_covering(tdb, int(booking["machine_id"]), booking["renter_id"], departure_date)
        if accepted is not None:
            rate_basis = accepted["rate_basis"]
            rate_source = "contract_snapshot"
            contract_id = int(accepted["id"])
            source = accepted
        elif proposed is not None:
            raise conflict(
                f"a proposed contract ({proposed['contract_number']}) covers this hire; an invoice can be raised only after the renter accepts it",
                current_state={"contract_id": proposed["id"], "contract_number": proposed["contract_number"], "status": proposed["status"]},
            )
        else:
            rate_basis = "hourly"
            rate_source = "catalogue"
            contract_id = None
            source = rates.find_rate(tdb, machine["machine_class"], departure_date)
        quantity = line_quantity_for(rate_basis, rental_hours)
        unit_rate = _unit_rate_for(rate_basis, source)
        subtotal = formula.line_subtotal(quantity, unit_rate)
        gst, total = formula.gst_and_total(subtotal, tax_rate)
        description = line_description or f"Hire of {machine['fleet_ref']} at {booking['site_name']}"
        invoice_id = tdb.insert("invoices", {
            "invoice_number": invoice_number, "booking_id": booking_id, "renter_id": booking["renter_id"],
            "machine_id": int(booking["machine_id"]), "contract_id": contract_id,
            "rate_basis": rate_basis, "rate_source": rate_source, "line_description": description,
            "line_quantity": quantity, "line_unit_rate": unit_rate, "hire_subtotal": subtotal,
            "gst_amount": gst, "total_amount": total, "issue_date": issue_date, "status": "issued",
            "issued_at": now, "cancelled_at": None, "cancel_reason": None, "cancel_credit_note_id": None,
            "created_by": viewer.user_id, "created_at": now, "updated_at": now,
        })
        tdb.insert("invoice_lines", {
            "invoice_id": invoice_id, "description": description, "line_quantity": quantity,
            "unit_rate": unit_rate, "rate_basis": rate_basis, "line_subtotal": subtotal, "created_at": now,
        })
        tdb.idempotent_save(key, "POST /invoices", "invoice", invoice_id, now)
        row = tdb.get("invoices", invoice_id)
        tdb.add_version("invoice", invoice_id, "created", viewer.user_id, now, new_value=invoice_reply(tdb, row, full=True))
        tdb.bump_chat_version(now)
        reply = invoice_reply(tdb, row, full=True)
        notice_info = {
            "renter_id": row["renter_id"], "invoice_number": invoice_number,
            "total": str(total), "gst": str(gst), "subtotal": str(subtotal),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "invoice_raised",
        f"Invoice {notice_info['invoice_number']} has been raised",
        f"Invoice {notice_info['invoice_number']} raised for machine {machine['fleet_ref']}: "
        f"hire subtotal {money.money_str(subtotal)} {money.currency()}, GST {money.money_str(gst)} {money.currency()}, total {money.money_str(total)} {money.currency()}. "
        "Payment is only recorded by Fleet101; no money is moved by this product.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "invoice.raised", resource_type="invoice", resource_id=invoice_id,
              details={"invoice_number": invoice_number, "booking_id": booking_id,
                       "total_amount": str(total), "gst_amount": str(gst)})
    return reply


@router.get("/invoices/{id}")
def read_invoice(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    invoice_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "invoices.read")
    tdb = db.tenant_db(viewer.tenant_id)
    invoice = scope.require_invoice_view(tdb, viewer, invoice_id)
    return invoice_reply(tdb, invoice)


@router.get("/invoices")
def list_invoices(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    scope.require_any(viewer, "invoices.read")
    status = validation.query_or_none(request, "status")
    if status is not None:
        validation.fixed_set(status, "status", INVOICE_STATUSES)
    tdb = db.tenant_db(viewer.tenant_id)
    where: dict[str, Any] = {}
    if status is not None:
        where["status"] = status
    if not viewer.is_owner:
        where["renter_id"] = viewer.user_id
    rows = tdb.read("invoices", where or None, order="-id")
    invoices = []
    for row in rows:
        reply = invoice_reply(tdb, row)
        if status is None or reply["status"] == status:
            invoices.append(reply)
    return {"invoices": invoices, "count": len(invoices)}


@router.post("/invoices/{id}/cancel")
def cancel_invoice(id: str, request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "invoices.manage")
    invoice_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route=f"POST /invoices/{invoice_id}/cancel",
                                 tenant_id=viewer.tenant_id, user_id=viewer.user_id, body={"reason": reason})
        hit = tdb.idempotent_hit(key)
        invoice = tdb.get("invoices", invoice_id)
        if not invoice:
            raise not_found("invoice not found")
        if hit:
            raise conflict("this invoice was already cancelled; the invoice stands as follows",
                           current_state=invoice_snapshot(tdb, tdb.get("invoices", invoice_id) or invoice))
        if invoice["status"] == "cancelled":
            raise conflict("this invoice is already cancelled", current_state=invoice_snapshot(tdb, invoice))
        figures = invoice_balance_summary(tdb, invoice)
        if figures["net_paid"] > 0:
            raise conflict(
                "this invoice has recorded payments; credit the unpaid remainder and record refunds against that credit first, then cancel",
                current_state={**invoice_snapshot(tdb, invoice), "net_paid": num(figures["net_paid"])},
            )
        credits = tdb.read("credit_notes", {"invoice_id": invoice_id})
        credits_total, credits_gst = _credit_totals(credits)
        remaining_total = q2(D(invoice["total_amount"]) - credits_total)
        credit_note_id: int | None = None
        new_credit_id: int | None = None
        if remaining_total > 0:
            tax_rate = money.tax_rate()
            remaining_gst = q2(D(invoice["gst_amount"]) - credits_gst)
            if remaining_gst < 0:
                remaining_gst = Decimal("0.00")
            if remaining_gst > remaining_total:
                remaining_gst = remaining_total
            remaining_subtotal = q2(remaining_total - remaining_gst)
            credit_number = next_credit_number(tdb, f"CN-{invoice['invoice_number']}-CANCEL")
            new_credit_id = tdb.insert("credit_notes", {
                "invoice_id": invoice_id, "credit_number": credit_number, "subtotal": remaining_subtotal,
                "gst_amount": remaining_gst, "total_amount": remaining_total,
                "reason": f"Invoice cancelled: {reason}", "source": "cancel",
                "created_by": viewer.user_id, "created_at": now,
            })
            credit = tdb.get("credit_notes", new_credit_id)
            tdb.add_version("credit_note", new_credit_id, "created", viewer.user_id, now,
                            new_value=credit_note_reply(credit))
            credit_note_id = new_credit_id
        elif credits:
            credit_note_id = credits[-1]["id"]
        tdb.idempotent_save(key, f"POST /invoices/{invoice_id}/cancel", "invoice_cancel", invoice_id, now)
        tdb.update_id("invoices", invoice_id, {
            "status": "cancelled", "cancelled_at": now, "cancel_reason": reason,
            "cancel_credit_note_id": credit_note_id, "updated_at": now,
        })
        tdb.add_version("invoice", invoice_id, "cancelled", viewer.user_id, now,
                        old_value={"status": figures["status"]}, new_value={"status": "cancelled", "credit_note_id": credit_note_id},
                        reason=reason)
        tdb.bump_chat_version(now)
        row = tdb.get("invoices", invoice_id)
        notice_info = {
            "renter_id": row["renter_id"], "invoice_number": row["invoice_number"],
            "credit_note_id": new_credit_id, "remaining": str(remaining_total),
        }
    message = f"Invoice {notice_info['invoice_number']} was cancelled. Reason: {reason}."
    if notice_info["credit_note_id"]:
        message += f" A linked credit note was raised for the remaining {notice_info['remaining']} {money.currency()}."
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "invoice_cancelled",
        f"Invoice {notice_info['invoice_number']} was cancelled", message,
    )
    audit_log(viewer.tenant_id, viewer.user_id, "invoice.cancelled", resource_type="invoice", resource_id=invoice_id,
              details={"reason": reason, "credit_note_id": credit_note_id})
    return {"id": invoice_id, "status": "cancelled", "cancelled_at": now, "credit_note_id": credit_note_id}


@router.post("/invoices/{id}/credit")
def credit_invoice(id: str, request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "invoices.manage")
    invoice_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["credit_number", "credit_subtotal", "reason"])
    credit_number = validation.need_str(body.get("credit_number"), "credit_number", max_len=80)
    credit_subtotal = validation.need_money(body.get("credit_subtotal"), "credit_subtotal")
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route=f"POST /invoices/{invoice_id}/credit",
                                 tenant_id=viewer.tenant_id, user_id=viewer.user_id,
                                 body={"credit_number": credit_number, "credit_subtotal": str(credit_subtotal), "reason": reason})
        hit = tdb.idempotent_hit(key)
        invoice = tdb.get("invoices", invoice_id)
        if not invoice:
            raise not_found("invoice not found")
        if hit:
            raise conflict("this credit note was already raised once; the invoice stands as follows",
                           current_state=invoice_snapshot(tdb, invoice))
        if invoice["status"] == "cancelled":
            raise conflict("a cancelled invoice takes no credit note", current_state=invoice_snapshot(tdb, invoice))
        if tdb.count("credit_notes", {"credit_number": credit_number}) > 0:
            raise field_error("credit_number", "another credit note already has this credit number")
        money.require_aud()
        tax_rate = money.tax_rate()
        gst, total = formula.gst_and_total(credit_subtotal, tax_rate)
        figures = invoice_balance_summary(tdb, invoice)
        remaining = q2(D(invoice["total_amount"]) - figures["credits_total"])
        if total > remaining:
            raise conflict(
                f"a credit note of {total} exceeds the invoice total less existing credits ({remaining})",
                current_state=invoice_snapshot(tdb, invoice),
            )
        credit_id = tdb.insert("credit_notes", {
            "invoice_id": invoice_id, "credit_number": credit_number, "subtotal": q2(credit_subtotal),
            "gst_amount": gst, "total_amount": total, "reason": reason, "source": "credit",
            "created_by": viewer.user_id, "created_at": now,
        })
        tdb.idempotent_save(key, f"POST /invoices/{invoice_id}/credit", "credit_note", credit_id, now)
        credit = tdb.get("credit_notes", credit_id)
        tdb.add_version("credit_note", credit_id, "created", viewer.user_id, now, new_value=credit_note_reply(credit))
        tdb.add_version("invoice", invoice_id, "credit_raised", viewer.user_id, now,
                        new_value={"credit_note_id": credit_id, "credit_number": credit_number,
                                   "gst_amount": str(gst), "total_amount": str(total)}, reason=reason)
        figures = invoice_balance_summary(tdb, invoice)
        if figures["status"] != invoice["status"]:
            tdb.update_id("invoices", invoice_id, {"status": figures["status"], "updated_at": now})
        tdb.bump_chat_version(now)
        notice_info = {
            "renter_id": invoice["renter_id"], "invoice_number": invoice["invoice_number"],
            "balance": str(figures["balance"]), "gst": str(gst), "total": str(total),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "credit_recorded",
        f"Credit note {credit_number} recorded on invoice {notice_info['invoice_number']}",
        f"Credit note {credit_number} was recorded on invoice {notice_info['invoice_number']}: subtotal "
        f"{money.money_str(credit_subtotal)} {money.currency()}, GST {money.money_str(gst)} {money.currency()}, total {money.money_str(total)} {money.currency()}. "
        f"Outstanding balance: {notice_info['balance']} {money.currency()}.",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "credit_note.raised", resource_type="credit_note", resource_id=credit_id,
              details={"invoice_id": invoice_id, "credit_number": credit_number, "total_amount": str(total),
                       "gst_amount": str(gst), "reason": reason})
    return {
        "id": credit_id, "invoice_id": invoice_id, "credit_number": credit_number,
        "subtotal": num(q2(credit_subtotal)), "gst_amount": num(gst), "total_amount": num(total),
        "created_at": now,
    }
