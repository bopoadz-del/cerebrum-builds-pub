"""Hold release-on-completion and cancellation-refund routes.

Release is allowed only on a marked_done job, is refused a second time and
moves nothing; it books the contractor net, the platform fee and the VAT as
three separate ledger lines, never merged, bounded by the held amount, and the
product verifies its own totals before commit so nothing is stored when the
check fails.  Cancellation refunds the frozen figures including the VAT through
compensating lines against the same hold.  After a release the customer's
'invoice on payment' email is attempted and its real status recorded.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from . import audit as audit_mod, config, db, invoices, lifecycle, notifications, rbac, security
from .adapters import payment_escrow_adapter as escrow_adapter
from .adapters import transaction_state_machine_adapter as tsm_adapter
from .models import conflict, forbidden, not_found, read_json_object, require_fields, require_text

router = APIRouter()


@router.post("/v1/jobs/{job_id}/release")
def release_payment(job_id: str, request: Request):
    user = security.current_user(request)
    idem_key = request.headers.get("idempotency-key") or ""
    with db.transaction() as conn:
        if idem_key:
            cached = db.get_idempotent(conn, user["user_id"], idem_key, f"release:{job_id}")
            if cached is not None:
                return cached
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        is_admin = rbac.is_admin(user)
        customer_profile = security.party_id(user, "customer")
        is_owner = bool(customer_profile and job["customer_profile_id"] == customer_profile)
        if not (is_admin or is_owner):
            raise forbidden("only the job's customer or a platform admin may release payment")
        actor_role = "admin" if is_admin and not is_owner else "customer"
        try:
            lifecycle.assert_transition(job["status"], "paid", actor_role)
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc) + "; money can only be released after the job is marked done")
        totals = escrow_adapter.job_totals(conn, job)
        if totals is None:
            raise conflict("no payment hold exists for this job")
        if escrow_adapter.has_release(conn, job_id):
            raise conflict("payment has already been released for this job; a second release moves nothing")
        if escrow_adapter.has_refund(conn, job_id):
            raise conflict("the payment hold was refunded on cancellation; nothing can be released")
        try:
            released = escrow_adapter.release(conn, user, job, totals)
        except RuntimeError as exc:
            raise conflict(f"{exc}")
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='paid', updated_at=? WHERE job_id=?", (now, job_id))
        paid_job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        invoice_row = invoices.ensure_paid_invoice(conn, user, paid_job, totals)
        invoice_dict = invoices.invoice_reply(invoice_row)
        reply = {
            "job_id": job_id,
            "status": "paid",
            "release_id": released["release_id"],
            "contractor_net_aed": float(totals["contractor_net_aed"]),
            "fee_aed": float(totals["fee_aed"]),
            "vat_aed": float(totals["vat_aed"]),
            "currency": totals["currency"],
        }
        audit_mod.append(conn, user, "payment.released", "job", job_id,
                         before={"status": job["status"]},
                         after={"status": "paid", "release_id": released["release_id"],
                                "entry_ids": released["entry_ids"],
                                "invoice_id": invoice_row["invoice_id"],
                                "contractor_net_aed": reply["contractor_net_aed"],
                                "fee_aed": reply["fee_aed"], "vat_aed": reply["vat_aed"],
                                "currency": reply["currency"]})
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "paid",
                                     {"release_id": released["release_id"]})
        if idem_key:
            db.store_idempotent(conn, user["user_id"], idem_key, f"release:{job_id}", reply)
        customer_user_id = rbac.profile_user_id(conn, job["customer_profile_id"])
        job_dict = dict(paid_job)
    if customer_user_id:
        notifications.send_invoice_on_payment(job_dict, invoice_dict, customer_user_id)
    return reply


@router.post("/v1/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["reason"])
    reason = require_text(data, "reason", max_len=1000)
    idem_key = request.headers.get("idempotency-key") or ""
    refund_result = None
    with db.transaction() as conn:
        if idem_key:
            cached = db.get_idempotent(conn, user["user_id"], idem_key, f"cancel:{job_id}")
            if cached is not None:
                return cached
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        is_admin = rbac.is_admin(user)
        customer_profile = security.party_id(user, "customer")
        is_owner = bool(customer_profile and job["customer_profile_id"] == customer_profile)
        if not (is_admin or is_owner):
            raise forbidden("only the job's customer or a platform admin may cancel the job")
        actor_role = "admin" if is_admin and not is_owner else "customer"
        try:
            lifecycle.assert_transition(job["status"], "cancelled", actor_role)
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc))
        totals = escrow_adapter.job_totals(conn, job)
        refund_amount = 0.0
        refund_status = "no_hold"
        if totals is not None:
            if escrow_adapter.has_release(conn, job_id):
                raise conflict("payment has already been released for this job; it cannot be cancelled")
            if escrow_adapter.has_refund(conn, job_id):
                raise conflict("the payment hold for this job has already been refunded")
            try:
                refund_result = escrow_adapter.refund(conn, user, job, totals)
            except RuntimeError as exc:
                raise conflict(f"{exc}")
            refund_amount = float(refund_result["refund_amount_aed"])
            refund_status = "refunded"
        before_snapshot = {
            "status": job["status"],
            "hold": ({"hold_id": totals["hold_id"], "agreed_price_aed": float(totals["agreed_price_aed"]),
                      "fee_aed": float(totals["fee_aed"]), "vat_aed": float(totals["vat_aed"]),
                      "contractor_net_aed": float(totals["contractor_net_aed"])} if totals else None),
        }
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='cancelled', cancel_reason=?, updated_at=? WHERE job_id=?",
                     (reason, now, job_id))
        if job["awarded_bid_id"]:
            awarded_bid = conn.execute("SELECT * FROM bids WHERE bid_id=?",
                                       (job["awarded_bid_id"],)).fetchone()
            if awarded_bid and awarded_bid["status"] == "awarded":
                conn.execute("UPDATE bids SET status='cancelled', updated_at=? WHERE bid_id=?",
                             (now, awarded_bid["bid_id"]))
                audit_mod.append(conn, user, "bid.cancelled", "bid", awarded_bid["bid_id"],
                                 before={"status": "awarded"},
                                 after={"status": "cancelled", "reason": reason})
        invoices.cancel_invoices_for_job(conn, user, job_id, reason)
        reply = {
            "job_id": job_id,
            "status": "cancelled",
            "refund_amount_aed": refund_amount,
            "refund_status": refund_status,
        }
        audit_mod.append(conn, user, "job.cancelled", "job", job_id,
                         before=before_snapshot,
                         after={"status": "cancelled", "reason": reason,
                                "refund_amount_aed": refund_amount, "refund_status": refund_status})
        if refund_result is not None:
            audit_mod.append(conn, user, "payment.refunded", "job", job_id,
                             before={"hold_id": totals["hold_id"]},
                             after={"refund_id": refund_result["refund_id"],
                                    "entry_ids": refund_result["entry_ids"],
                                    "refund_amount_aed": refund_amount, "currency": totals["currency"]})
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "cancelled",
                                     {"reason": reason, "refund_status": refund_status})
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "job", job_id, "cancel")
        if idem_key:
            db.store_idempotent(conn, user["user_id"], idem_key, f"cancel:{job_id}", reply)
    return reply
