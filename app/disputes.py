"""Dispute routes on a booking: raise and decide.

The renter of a booking may raise a dispute on their own booking and the owner on a tenant
booking; anyone else answers 404. Only the owner decides (for_renter or for_owner) with a
reason. A for_renter decision on a booking with an invoice creates a linked credit note,
capped at the invoice total less existing credits; the credit note keeps its own GST line and
its link to the invoice. When the person who decides is the person who raised it, the record
says one and the same person did both.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends

from . import auth, db, invoices, money, notifications, scope, state, validation
from .errors import conflict, field_error, not_found
from .money import D, num, q2
from .payments import invoice_balance_summary, invoice_state
from .scope import Viewer, require_owner
from .timeutil import now_iso

router = APIRouter()

DECISIONS = ("for_renter", "for_owner")


def _dispute_reply(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"], "booking_id": row["booking_id"], "status": row["status"],
        "reason": row["reason"], "raised_by_role": row["raised_by_role"], "raised_at": row["raised_at"],
        "decision": row.get("decision"), "credit_note_id": row.get("credit_note_id"),
        "decided_at": row.get("decided_at"), "same_person_decided": bool(row.get("same_person_decided")),
    }


@router.post("/bookings/{id}/disputes")
def raise_dispute(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    booking_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["reason"])
    reason = validation.need_str(body.get("reason"), "reason", max_len=1000)
    scope.require_any(viewer, "disputes.raise")
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        booking = scope.require_booking_view(tdb, viewer, booking_id)
        if booking["status"] in ("closed", "cancelled"):
            raise conflict(
                "this hire is closed and takes no new work; only a recorded correction by the owner is allowed",
                current_state={"id": booking["id"], "status": booking["status"], "site_name": booking["site_name"]},
            )
        existing = tdb.read("booking_disputes", {"booking_id": booking_id, "status": "open"}, limit=1)
        if existing:
            raise conflict("this booking already has an open dispute", current_state=_dispute_reply(existing[0]))
        dispute_id = tdb.insert("booking_disputes", {
            "booking_id": booking_id, "status": "open", "reason": reason, "raised_by": viewer.user_id,
            "raised_by_role": viewer.role, "raised_at": now, "decision": None, "decision_reason": None,
            "decided_by": None, "decided_by_role": None, "decided_at": None, "same_person_decided": False,
            "credit_note_id": None, "invoice_id": None, "credit_amount": None,
        })
        row = tdb.get("booking_disputes", dispute_id)
        tdb.add_version("dispute", dispute_id, "raised", viewer.user_id, now, new_value=_dispute_reply(row))
        tdb.bump_chat_version(now)
        owner = scope.owner_contact(tdb)
        renter_id = booking["renter_id"]
        fleet_ref = (tdb.get("machines", int(booking["machine_id"])) or {}).get("fleet_ref") or str(booking["machine_id"])
    state.booking_disputed(viewer.tenant_id, booking_id, viewer.role)
    recipient = renter_id if viewer.is_owner else (owner["user_id"] if owner else None)
    if recipient:
        notifications.raise_notice(
            viewer.tenant_id, recipient, "dispute_raised",
            f"A dispute was raised on booking #{booking_id} ({fleet_ref})",
            f"A dispute was raised on the hire of machine {fleet_ref}: {reason}",
        )
    audit_log(viewer.tenant_id, viewer.user_id, "dispute.raised", resource_type="dispute", resource_id=dispute_id,
              details={"booking_id": booking_id, "reason": reason})
    return {
        "id": dispute_id, "booking_id": booking_id, "status": "open", "reason": reason,
        "raised_by_role": viewer.role, "raised_at": now,
    }


@router.post("/disputes/{id}/decide")
def decide_dispute(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "disputes.decide")
    dispute_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["decision", "reason"])
    decision = validation.fixed_set(body.get("decision"), "decision", DECISIONS)
    reason = validation.need_str(body.get("reason"), "reason", max_len=1000)
    credit_amount = None
    if validation.has(body, "credit_amount"):
        if decision != "for_renter":
            raise field_error("credit_amount", "a credit amount is only for a for_renter decision")
        credit_amount = validation.need_money(body.get("credit_amount"), "credit_amount")
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        dispute = tdb.get("booking_disputes", dispute_id)
        if not dispute:
            raise not_found("dispute not found")
        if dispute["status"] != "open":
            raise conflict("this dispute has already been decided", current_state=_dispute_reply(dispute))
        booking = tdb.get("bookings", int(dispute["booking_id"]))
        if not booking:
            raise not_found("booking not found")
        credit_note_id: int | None = None
        invoice_id: int | None = None
        credited_total: Decimal | None = None
        credit_number: str | None = None
        if decision == "for_renter":
            all_invoices = tdb.read("invoices", {"booking_id": int(booking["id"])}, order="-id")
            invoice = next((inv for inv in all_invoices if inv["status"] != "cancelled"), None)
            if invoice is not None:
                invoice_id = int(invoice["id"])
                figures = invoice_balance_summary(tdb, invoice)
                remaining = q2(D(invoice["total_amount"]) - figures["credits_total"])
                if remaining <= 0:
                    raise conflict("this invoice is already fully credited; no further credit can be raised",
                                   current_state=invoice_state(tdb, invoice))
                money.require_aud()
                tax_rate = money.tax_rate()
                if credit_amount is not None:
                    if credit_amount > remaining:
                        raise conflict(
                            f"the credit amount {credit_amount} exceeds the invoice total less existing credits ({remaining})",
                            current_state=invoice_state(tdb, invoice),
                        )
                    subtotal, gst, total = invoices.split_inclusive(credit_amount, tax_rate)
                else:
                    credits = tdb.read("credit_notes", {"invoice_id": invoice_id})
                    _, credits_gst = invoices._credit_totals(credits)
                    remaining_gst = q2(D(invoice["gst_amount"]) - credits_gst)
                    if remaining_gst < 0:
                        remaining_gst = Decimal("0.00")
                    if remaining_gst > remaining:
                        remaining_gst = remaining
                    subtotal = q2(remaining - remaining_gst)
                    gst = remaining_gst
                    total = remaining
                credit_number = invoices.next_credit_number(tdb, f"CN-{invoice['invoice_number']}-DISPUTE-{dispute_id}")
                credit_note_id = tdb.insert("credit_notes", {
                    "invoice_id": invoice_id, "credit_number": credit_number, "subtotal": subtotal,
                    "gst_amount": gst, "total_amount": total, "reason": f"Dispute #{dispute_id} decided for the renter: {reason}",
                    "source": "dispute", "created_by": viewer.user_id, "created_at": now,
                })
                credit = tdb.get("credit_notes", credit_note_id)
                credited_total = total
                tdb.add_version("credit_note", credit_note_id, "created", viewer.user_id, now,
                                new_value=invoices.credit_note_reply(credit))
                tdb.add_version("invoice", invoice_id, "credit_raised", viewer.user_id, now,
                                new_value={"credit_note_id": credit_note_id, "credit_number": credit_number,
                                           "gst_amount": str(gst), "total_amount": str(total)}, reason=reason)
                after = invoice_balance_summary(tdb, invoice)
                if after["status"] != invoice["status"]:
                    tdb.update_id("invoices", invoice_id, {"status": after["status"], "updated_at": now})
        same_person = dispute["raised_by"] == viewer.user_id
        tdb.update_id("booking_disputes", dispute_id, {
            "status": "decided", "decision": decision, "decision_reason": reason,
            "decided_by": viewer.user_id, "decided_by_role": viewer.role, "decided_at": now,
            "same_person_decided": same_person, "credit_note_id": credit_note_id,
            "invoice_id": invoice_id, "credit_amount": credited_total,
        })
        row = tdb.get("booking_disputes", dispute_id)
        tdb.add_version("dispute", dispute_id, "decided", viewer.user_id, now,
                        old_value={"status": "open"},
                        new_value={"status": "decided", "decision": decision, "credit_note_id": credit_note_id,
                                   "same_person_decided": same_person}, reason=reason)
        tdb.bump_chat_version(now)
        renter_id = booking["renter_id"]
        owner = scope.owner_contact(tdb)
        recipient = renter_id if renter_id else (owner["user_id"] if owner else None)
    state.booking_dispute_decided(viewer.tenant_id, int(dispute["booking_id"]), decision, dispute_id)
    message = f"Dispute #{dispute_id} on booking #{dispute['booking_id']} was decided {decision}. Reason: {reason}."
    if credit_note_id:
        message += f" Credit note {credit_number} was raised for {money.money_str(credited_total)} {money.currency()} (GST shown separately)."
    if recipient:
        notifications.raise_notice(
            viewer.tenant_id, recipient, "dispute_decided",
            f"Dispute #{dispute_id} was decided {decision}", message,
        )
    audit_log(viewer.tenant_id, viewer.user_id, "dispute.decided", resource_type="dispute", resource_id=dispute_id,
              details={"booking_id": int(dispute["booking_id"]), "decision": decision, "reason": reason,
                       "credit_note_id": credit_note_id, "same_person_decided": same_person})
    return {
        "id": dispute_id, "status": "decided", "decision": decision, "reason": reason,
        "credit_note_id": credit_note_id, "decided_at": now,
    }
