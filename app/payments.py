"""Payments, refunds, balances and payment corrections.

The product only records what was paid: no card is charged and no bank transfer is made,
and the reply, the page, the invoice PDF and the notice say so. A payment is refused when it
exceeds the invoice's outstanding balance, checked and written in the same transaction as the
insert, so a race records once or is refused with how the record stands now. Part payments
add up to the cent; a refund is recorded against a credit note and never above the credit's
remaining total or above net payments. A payment correction keeps the old value and
recomputes the balance without letting net payments exceed the invoice total.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, formula, money, notifications, scope, validation, workflows
from .errors import ProductError, conflict, field_error, not_found
from .money import D, num, q2
from .scope import Viewer, require_owner
from .timeutil import now_iso, parse_date

router = APIRouter()

PAYMENT_METHODS = ("cash", "bank_transfer", "cheque", "card_recorded", "other")
PAYMENT_NOTE = "Payment is only recorded by Fleet101; no money is moved by this product."
PAYMENT_CORRECTION_FIELDS = ("payment_date", "amount", "method", "reference")

_ZERO = Decimal("0.00")


def _sum(rows: list[dict[str, Any]], key: str) -> Decimal:
    total = _ZERO
    for row in rows:
        value = row.get(key)
        if value is not None:
            total += D(value)
    return q2(total)


def invoice_balance_summary(tdb: db.TenantDB, invoice: dict[str, Any]) -> dict[str, Any]:
    """total, net paid (paid minus refunded), credits and balance = total - paid + refunds - credits."""
    invoice_id = int(invoice["id"])
    payments = tdb.read("payments", {"invoice_id": invoice_id})
    refunds = tdb.read("refunds", {"invoice_id": invoice_id})
    credits = tdb.read("credit_notes", {"invoice_id": invoice_id})
    total = q2(invoice["total_amount"])
    paid = _sum(payments, "amount")
    refunded = _sum(refunds, "amount")
    net_paid = q2(paid - refunded)
    credits_total = _sum(credits, "total_amount")
    balance = q2(total - net_paid - credits_total)
    if invoice.get("status") == "cancelled":
        status = "cancelled"
    elif balance <= 0 and net_paid <= 0 and credits_total > 0:
        status = "credited"
    elif balance <= 0:
        status = "paid"
    elif net_paid > 0:
        status = "partially_paid"
    else:
        status = "issued"
    return {
        "invoice_id": invoice_id, "total_amount": total, "paid_total": paid,
        "refunded_total": refunded, "net_paid": net_paid, "amount_paid": net_paid,
        "credits_total": credits_total, "balance": balance, "status": status,
    }


def _refresh_invoice_status(tdb: db.TenantDB, invoice: dict[str, Any], at: str) -> dict[str, Any]:
    figures = invoice_balance_summary(tdb, invoice)
    if invoice.get("status") != "cancelled" and figures["status"] != invoice.get("status"):
        tdb.update_id("invoices", int(invoice["id"]), {"status": figures["status"], "updated_at": at})
    return figures


def _rename_product_fields(payment: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": payment["id"], "invoice_id": payment["invoice_id"], "payment_date": payment["payment_date"],
        "amount": num(payment["amount"]), "method": payment["method"], "reference": payment["reference"],
    }


@router.post("/invoices/{id}/payments")
def record_payment(id: str, request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "payments.manage")
    money.require_aud()
    invoice_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["payment_date", "amount", "method", "reference"])
    payment_date = parse_date(body.get("payment_date"), "payment_date").isoformat()
    amount = validation.need_money(body.get("amount"), "amount")
    method = validation.fixed_set(body.get("method"), "method", PAYMENT_METHODS)
    reference = validation.need_str(body.get("reference"), "reference", max_len=120)
    from .audit_adapter import log as audit_log

    now = now_iso()
    notice_info: dict[str, Any] = {}
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route=f"POST /invoices/{invoice_id}/payments",
                                 tenant_id=viewer.tenant_id, user_id=viewer.user_id,
                                 body={"payment_date": payment_date, "amount": str(amount), "method": method, "reference": reference})
        hit = tdb.idempotent_hit(key)
        if hit:
            existing_payment = tdb.get("payments", int(hit["resource_id"]))
            invoice = tdb.get("invoices", invoice_id)
            raise conflict("this payment was already recorded once; the invoice stands as follows",
                           current_state=invoice_state(tdb, invoice) if invoice else None)
        invoice = tdb.get("invoices", invoice_id)
        if not invoice:
            raise not_found("invoice not found")
        if invoice["status"] == "cancelled":
            raise conflict("a cancelled invoice takes no payment", current_state=invoice_state(tdb, invoice))
        figures = invoice_balance_summary(tdb, invoice)
        if figures["balance"] <= 0:
            raise conflict("this invoice has no outstanding balance", current_state=invoice_state(tdb, invoice))
        if amount > figures["balance"]:
            raise conflict(
                f"a payment of {amount} exceeds the outstanding balance of {figures['balance']}",
                current_state=invoice_state(tdb, invoice),
            )
        if tdb.count("payments", {"invoice_id": invoice_id, "reference": reference}) > 0:
            raise field_error("reference", "a payment with this reference is already recorded against this invoice")
        amount = formula.part_payment_note(amount)
        payment_id = tdb.insert("payments", {
            "invoice_id": invoice_id, "payment_date": payment_date, "amount": amount,
            "method": method, "reference": reference, "recorded_by": viewer.user_id,
            "recorded_at": now, "created_at": now, "updated_at": now,
        })
        tdb.idempotent_save(key, f"POST /invoices/{invoice_id}/payments", "payment", payment_id, now)
        payment = tdb.get("payments", payment_id)
        tdb.add_version("payment", payment_id, "created", viewer.user_id, now, new_value=_rename_product_fields(payment))
        tdb.add_version("invoice", invoice_id, "payment_recorded", viewer.user_id, now,
                        new_value={"payment_id": payment_id, "amount": str(amount), "reference": reference})
        figures = _refresh_invoice_status(tdb, invoice, now)
        tdb.bump_chat_version(now)
        notice_info = {
            "renter_id": invoice["renter_id"], "invoice_number": invoice["invoice_number"],
            "balance": str(figures["balance"]),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "payment_recorded",
        f"Payment recorded on invoice {notice_info['invoice_number']}",
        f"A payment of {money.money_str(amount)} {money.currency()} by {method} (reference {reference}) was recorded on invoice "
        f"{notice_info['invoice_number']}. Outstanding balance: {notice_info['balance']} {money.currency()}. {PAYMENT_NOTE}",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "payment.recorded", resource_type="payment", resource_id=payment_id,
              details={"invoice_id": invoice_id, "amount": str(amount), "method": method, "reference": reference})
    return {
        "id": payment_id, "invoice_id": invoice_id, "payment_date": payment_date,
        "amount": num(amount), "method": method, "reference": reference,
        "amount_paid": num(figures["net_paid"]), "balance": num(figures["balance"]),
        "note": PAYMENT_NOTE,
    }


def invoice_state(tdb: db.TenantDB, invoice: dict[str, Any]) -> dict[str, Any]:
    figures = invoice_balance_summary(tdb, invoice)
    return {
        "id": invoice["id"], "invoice_number": invoice["invoice_number"], "status": figures["status"],
        "total_amount": num(figures["total_amount"]), "amount_paid": num(figures["net_paid"]),
        "credits_total": num(figures["credits_total"]), "balance": num(figures["balance"]),
    }


def _parse_payment_new_value(field_name: str, value: Any) -> Any:
    if field_name == "payment_date":
        return parse_date(value, "new_value").isoformat()
    if field_name == "amount":
        return validation.need_money(value, "new_value")
    if field_name == "method":
        return validation.fixed_set(value, "new_value", PAYMENT_METHODS)
    if field_name == "reference":
        return validation.need_str(value, "new_value", max_len=120)
    raise field_error("field_name", f"must be one of {', '.join(PAYMENT_CORRECTION_FIELDS)}")


@router.post("/payments/{id}/corrections")
def correct_payment(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "payments.manage")
    money.require_aud()
    payment_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["field_name", "new_value", "reason"])
    field_name = validation.fixed_set(body.get("field_name"), "field_name", PAYMENT_CORRECTION_FIELDS)
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    new_value = _parse_payment_new_value(field_name, body.get("new_value"))
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        payment = tdb.get("payments", payment_id)
        if not payment:
            raise not_found("payment not found")
        invoice = tdb.get("invoices", int(payment["invoice_id"]))
        if not invoice:
            raise not_found("invoice not found")
        if invoice["status"] == "cancelled":
            raise conflict("a cancelled invoice takes no payment correction", current_state=invoice_state(tdb, invoice))
        old_value = payment.get(field_name)
        if field_name == "amount":
            old_cmp = q2(old_value)
            new_cmp = q2(new_value)
        else:
            old_cmp = str(old_value) if old_value is not None else None
            new_cmp = str(new_value)
        if str(old_cmp) == str(new_cmp):
            raise field_error("new_value", "the new value is the same as the old value; a correction must change it")
        if field_name == "reference":
            for other in tdb.read("payments", {"invoice_id": int(payment["invoice_id"]), "reference": new_value}):
                if int(other["id"]) != payment_id:
                    raise field_error("new_value", "reference is already recorded against this invoice by another payment")
        if field_name == "amount":
            if new_value > q2(invoice["total_amount"]):
                raise field_error("new_value", "a payment cannot be more than the invoice total")
            refunds = tdb.read("refunds", {"invoice_id": int(payment["invoice_id"])})
            refunded = _sum(refunds, "amount")
            payments_rows = tdb.read("payments", {"invoice_id": int(payment["invoice_id"])})
            total_paid_after = _sum(payments_rows, "amount") - q2(old_value) + q2(new_value)
            net_after = q2(total_paid_after - refunded)
            if net_after < 0:
                raise conflict(
                    f"the correction would leave net payments below the refunds already recorded ({refunded})",
                    current_state=invoice_state(tdb, invoice),
                )
            if net_after > q2(invoice["total_amount"]):
                raise conflict(
                    f"the correction would make net payments {net_after}, more than the invoice total {q2(invoice['total_amount'])}",
                    current_state=invoice_state(tdb, invoice),
                )
        tdb.update_id("payments", payment_id, {field_name: new_value, "updated_at": now})
        updated = tdb.get("payments", payment_id)
        version = tdb.add_version("payment", payment_id, "corrected", viewer.user_id, now,
                                  old_value={field_name: str(old_value)}, new_value={field_name: str(new_value)},
                                  reason=reason, field_name=field_name)
        correction_id = tdb.add_correction("payment", payment_id, field_name, str(old_value), str(new_value),
                                           reason, viewer.user_id, now, version)
        figures = _refresh_invoice_status(tdb, invoice, now)
        tdb.add_version("invoice", int(invoice["id"]), "payment_corrected", viewer.user_id, now,
                        new_value={"payment_id": payment_id, "field_name": field_name, "value": str(new_value)}, reason=reason)
        tdb.bump_chat_version(now)
        notice_info = {
            "renter_id": invoice["renter_id"], "invoice_number": invoice["invoice_number"],
            "balance": str(figures["balance"]),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "payment_corrected",
        f"Payment correction recorded on invoice {notice_info['invoice_number']}",
        f"A payment on invoice {notice_info['invoice_number']} was corrected ({field_name}: "
        f"{old_value} to {new_value}). Reason: {reason}. Outstanding balance: {notice_info['balance']} {money.currency()}. {PAYMENT_NOTE}",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "payment.corrected", resource_type="payment", resource_id=payment_id,
              details={"invoice_id": invoice["id"], "field_name": field_name, "old_value": str(old_value),
                       "new_value": str(new_value), "reason": reason})
    return {
        "id": correction_id, "payment_id": payment_id, "field_name": field_name,
        "old_value": str(old_value), "new_value": str(new_value), "reason": reason,
        "corrected_by": viewer.user_id, "corrected_at": now, "version": version,
        "amount_paid": num(figures["net_paid"]), "balance": num(figures["balance"]),
    }


@router.post("/invoices/{id}/refunds")
def record_refund(id: str, request: Request, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "payments.manage")
    money.require_aud()
    invoice_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["refund_date", "amount", "method", "reference", "credit_note_id"])
    refund_date = parse_date(body.get("refund_date"), "refund_date").isoformat()
    amount = validation.need_money(body.get("amount"), "amount")
    method = validation.fixed_set(body.get("method"), "method", PAYMENT_METHODS)
    reference = validation.need_str(body.get("reference"), "reference", max_len=120)
    credit_note_id = validation.parse_id(body.get("credit_note_id"), "credit_note_id")
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        key = db.idempotency_key(request=request, route=f"POST /invoices/{invoice_id}/refunds",
                                 tenant_id=viewer.tenant_id, user_id=viewer.user_id,
                                 body={"refund_date": refund_date, "amount": str(amount), "method": method,
                                       "reference": reference, "credit_note_id": credit_note_id})
        hit = tdb.idempotent_hit(key)
        if hit:
            invoice = tdb.get("invoices", invoice_id)
            raise conflict("this refund was already recorded once; the invoice stands as follows",
                           current_state=invoice_state(tdb, invoice) if invoice else None)
        invoice = tdb.get("invoices", invoice_id)
        if not invoice:
            raise not_found("invoice not found")
        credit = tdb.get("credit_notes", credit_note_id)
        if not credit:
            raise not_found("credit note not found")
        if int(credit["invoice_id"]) != invoice_id:
            raise field_error("credit_note_id", "this credit note belongs to another invoice")
        figures = invoice_balance_summary(tdb, invoice)
        credit_refunds = tdb.read("refunds", {"credit_note_id": credit_note_id})
        already_refunded = _sum(credit_refunds, "amount")
        credit_remaining = q2(D(credit["total_amount"]) - already_refunded)
        if amount > credit_remaining:
            raise conflict(
                f"a refund of {amount} exceeds the credit note's remaining total of {credit_remaining}",
                current_state=invoice_state(tdb, invoice),
            )
        if amount > figures["net_paid"]:
            raise conflict(
                f"a refund of {amount} exceeds the net payments recorded on this invoice ({figures['net_paid']})",
                current_state=invoice_state(tdb, invoice),
            )
        amount = formula.part_payment_note(amount)
        refund_id = tdb.insert("refunds", {
            "invoice_id": invoice_id, "credit_note_id": credit_note_id, "refund_date": refund_date,
            "amount": amount, "method": method, "reference": reference,
            "recorded_by": viewer.user_id, "recorded_at": now,
        })
        tdb.idempotent_save(key, f"POST /invoices/{invoice_id}/refunds", "refund", refund_id, now)
        refund = tdb.get("refunds", refund_id)
        tdb.add_version("refund", refund_id, "created", viewer.user_id, now, new_value={
            "invoice_id": invoice_id, "credit_note_id": credit_note_id, "amount": str(amount),
            "method": method, "reference": reference,
        })
        tdb.add_version("invoice", invoice_id, "refund_recorded", viewer.user_id, now,
                        new_value={"refund_id": refund_id, "credit_note_id": credit_note_id, "amount": str(amount), "reference": reference})
        figures = _refresh_invoice_status(tdb, invoice, now)
        tdb.bump_chat_version(now)
        notice_info = {
            "renter_id": invoice["renter_id"], "invoice_number": invoice["invoice_number"],
            "credit_number": credit["credit_number"], "balance": str(figures["balance"]),
        }
    notifications.raise_notice(
        viewer.tenant_id, notice_info["renter_id"], "refund_recorded",
        f"Refund recorded on invoice {notice_info['invoice_number']}",
        f"A refund of {money.money_str(amount)} {money.currency()} by {method} (reference {reference}) was recorded against credit note "
        f"{notice_info['credit_number']} on invoice {notice_info['invoice_number']}. Outstanding balance: {notice_info['balance']} {money.currency()}. "
        f"{PAYMENT_NOTE}",
    )
    audit_log(viewer.tenant_id, viewer.user_id, "refund.recorded", resource_type="refund", resource_id=refund_id,
              details={"invoice_id": invoice_id, "credit_note_id": credit_note_id, "amount": str(amount)})
    return {
        "id": refund_id, "invoice_id": invoice_id, "refund_date": refund_date,
        "amount": num(amount), "method": method, "reference": reference,
        "credit_note_id": credit_note_id, "balance": num(figures["balance"]),
        "note": PAYMENT_NOTE,
    }


@router.get("/invoices/{id}/payments")
def list_payments(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    invoice_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "invoices.read")
    tdb = db.tenant_db(viewer.tenant_id)
    scope.require_invoice_view(tdb, viewer, invoice_id)
    payments = tdb.read("payments", {"invoice_id": invoice_id}, order="-id")
    refunds = tdb.read("refunds", {"invoice_id": invoice_id}, order="-id")
    items: list[dict[str, Any]] = []
    for p in payments:
        items.append({
            "id": p["id"], "kind": "payment", "invoice_id": p["invoice_id"],
            "payment_date": p["payment_date"], "date": p["payment_date"], "amount": num(p["amount"]),
            "method": p["method"], "reference": p["reference"], "recorded_at": p.get("recorded_at"),
        })
    for r in refunds:
        items.append({
            "id": r["id"], "kind": "refund", "invoice_id": r["invoice_id"],
            "refund_date": r["refund_date"], "date": r["refund_date"], "amount": num(r["amount"]),
            "method": r["method"], "reference": r["reference"], "credit_note_id": r["credit_note_id"],
            "recorded_at": r.get("recorded_at"),
        })
    items.sort(key=lambda x: (x.get("recorded_at") or "", int(x["id"])), reverse=True)
    return {"payments": items, "count": len(items)}


@router.get("/invoices/{id}/balance")
def invoice_balance(id: str, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    invoice_id = validation.parse_id(id, "id")
    scope.require_any(viewer, "invoices.read")
    tdb = db.tenant_db(viewer.tenant_id)
    invoice = scope.require_invoice_view(tdb, viewer, invoice_id)
    figures = invoice_balance_summary(tdb, invoice)
    return {
        "invoice_id": invoice_id, "total_amount": num(figures["total_amount"]),
        "amount_paid": num(figures["net_paid"]), "credits_total": num(figures["credits_total"]),
        "balance": num(figures["balance"]), "status": figures["status"],
    }
