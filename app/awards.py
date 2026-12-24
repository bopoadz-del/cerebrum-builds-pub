"""Customer award route: pick one bid, close the rest and freeze the hold.

The caller's customer party must own the open job; the bid must be active on
that job; the contractor's required certificates for the trade must all be
approved (readiness_engine) and an approved governance record must exist for
that contractor party and trade.  The chosen bid becomes the agreed price,
every other bid on the job is closed rejected for good, price, fee, VAT and net
are frozen into an immutable AED hold, and the contractor's 'bid awarded' email
is then attempted with its real result recorded.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import audit as audit_mod, config, db, money, notifications, rbac, security
from . import models as m
from .adapters import governance_gate_adapter as governance_adapter
from .adapters import payment_escrow_adapter as escrow_adapter
from .adapters import readiness_engine_adapter as readiness_adapter
from .adapters import transaction_state_machine_adapter as tsm_adapter
from .models import (
    conflict,
    forbidden,
    hold_snapshot,
    not_found,
    read_json_object,
    require_fields,
)

router = APIRouter()


@router.post("/v1/jobs/{job_id}/award")
async def award_job(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["bid_id"])
    bid_id = data.get("bid_id")
    if not isinstance(bid_id, str) or not bid_id.strip():
        raise m.unprocessable("bid_id", "must be the bid id of a bid on this job")
    bid_id = bid_id.strip()
    idem_key = request.headers.get("idempotency-key") or ""
    with db.transaction() as conn:
        if idem_key:
            cached = db.get_idempotent(conn, user["user_id"], idem_key, f"award:{job_id}")
            if cached is not None:
                return cached
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise not_found("job")
        customer_profile = security.party_id(user, "customer")
        if not customer_profile:
            raise forbidden("requires the customer role; only the job's customer may award a bid")
        if job["customer_profile_id"] != customer_profile:
            raise not_found("job")
        if job["status"] != "open":
            raise conflict(f"bid can only be awarded on an open job; job is {job['status']}")
        bid = conn.execute("SELECT * FROM bids WHERE bid_id=?", (bid_id,)).fetchone()
        if not bid or bid["job_id"] != job_id:
            raise not_found("bid")
        if bid["status"] != "active":
            raise conflict(f"bid is {bid['status']}; only an active bid can be awarded")
        contractor_profile = bid["contractor_profile_id"]
        readiness = readiness_adapter.evaluate(conn, contractor_profile, job["trade_category"])
        gov_ok, gov_reason = governance_adapter.require_approved(conn, contractor_profile, job["trade_category"])
        if not readiness["passed"] or not gov_ok:
            reasons = []
            if not readiness["passed"]:
                reasons.append("certificates not approved: " + "; ".join(readiness["unmet"]))
            if not gov_ok:
                reasons.append(f"governance: {gov_reason}")
            raise conflict("contractor is not eligible to be awarded this job - " + " | ".join(reasons))

        quote = escrow_adapter.fee_quote(bid["amount_aed"], bool(job["tax_inclusive"]))
        now = config.now_iso()
        before_job = m.job_reply(job, None)
        conn.execute(
            "UPDATE bids SET status='awarded', updated_at=? WHERE bid_id=?", (now, bid_id)
        )
        audit_mod.append(conn, user, "bid.accepted", "bid", bid_id,
                         before={"status": "active"}, after={"status": "awarded"})
        other_bids = conn.execute(
            "SELECT bid_id FROM bids WHERE job_id=? AND bid_id<>? AND status='active'",
            (job_id, bid_id),
        ).fetchall()
        for other in other_bids:
            conn.execute("UPDATE bids SET status='rejected', updated_at=? WHERE bid_id=?",
                         (now, other["bid_id"]))
            audit_mod.append(conn, user, "bid.rejected", "bid", other["bid_id"],
                             before={"status": "active"}, after={"status": "rejected"})
        conn.execute(
            "UPDATE jobs SET status='awarded', agreed_price_aed=?, fee_aed=?, vat_aed=?, "
            "contractor_net_aed=?, awarded_bid_id=?, awarded_contractor_profile_id=?, updated_at=? "
            "WHERE job_id=?",
            (f"{quote['agreed_price_aed']:.2f}", f"{quote['fee_aed']:.2f}",
             f"{quote['vat_aed']:.2f}", f"{quote['contractor_net_aed']:.2f}",
             bid_id, contractor_profile, now, job_id),
        )
        awarded_job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        hold_row, _quote = escrow_adapter.create_hold(conn, user, awarded_job, bid["amount_aed"],
                                                      bool(job["tax_inclusive"]))
        after_job = m.job_reply(awarded_job, escrow_adapter.job_totals(conn, awarded_job))
        audit_mod.append(conn, user, "job.awarded", "job", job_id, before=before_job, after=after_job)
        audit_mod.append(conn, user, "hold.created", "hold", hold_row["hold_id"], before=None,
                         after=hold_snapshot(hold_row))
        tsm_adapter.audit_transition(conn, user, job_id, "open", "awarded",
                                     {"awarded_bid_id": bid_id,
                                      "awarded_contractor_profile_id": contractor_profile})
        reply = {
            "job_id": job_id,
            "status": "awarded",
            "awarded_bid_id": bid_id,
            "agreed_price_aed": float(quote["agreed_price_aed"]),
            "currency": quote["currency"],
            "fee_aed": float(quote["fee_aed"]),
            "vat_aed": float(quote["vat_aed"]),
            "contractor_net_aed": float(quote["contractor_net_aed"]),
            "hold_id": hold_row["hold_id"],
        }
        if idem_key:
            db.store_idempotent(conn, user["user_id"], idem_key, f"award:{job_id}", reply)
        contractor_user_id = rbac.profile_user_id(conn, contractor_profile)
        job_dict = dict(awarded_job)
        bid_dict = m.bid_reply(conn.execute("SELECT * FROM bids WHERE bid_id=?", (bid_id,)).fetchone())
    if contractor_user_id:
        notifications.send_bid_awarded(job_dict, bid_dict, contractor_user_id, user["full_name"])
    return reply
