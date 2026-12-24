"""Contractor bid routes: place, edit, withdraw, list on a job and list own bids.

An approved contractor submits an AED amount, an estimated duration and a note
on an open job; one active bid per contractor party per job is enforced and no
bid is taken once the job is awarded.  Placing a bid attempts the customer's
'bid received' email and records its real result.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from . import audit as audit_mod, config, db, notifications, rbac, security
from .adapters import offer_bidding_adapter as bidding_adapter
from .models import (
    bid_reply,
    conflict,
    forbidden,
    not_found,
    read_json_object,
    require_fields,
    unprocessable,
)

router = APIRouter()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _bid_out(conn, row) -> dict:
    return bid_reply(row, rbac.profile_name(conn, row["contractor_profile_id"]))


def _fetch_bid(conn, bid_id: str):
    return conn.execute("SELECT * FROM bids WHERE bid_id=?", (bid_id,)).fetchone()


def _require_bid(conn, bid_id: str):
    bid = _fetch_bid(conn, bid_id)
    if not bid:
        raise not_found("bid")
    return bid


@router.post("/v1/jobs/{job_id}/bids")
async def place_bid(job_id: str, request: Request):
    user = security.current_user(request)
    contractor_profile = security.require_party(user, "contractor")
    data = await read_json_object(request)
    require_fields(data, ["amount_aed", "currency", "duration_days"])
    normalized = bidding_adapter.validate_bid(data)
    customer_user_id = None
    contractor_name = user["full_name"]
    with db.transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise not_found("job")
        if job["status"] != "open":
            raise conflict(f"bids are closed: job is {job['status']}, bids are only taken on an open job")
        existing = conn.execute(
            "SELECT bid_id FROM bids WHERE job_id=? AND contractor_profile_id=? AND status='active'",
            (job_id, contractor_profile),
        ).fetchone()
        if existing:
            raise conflict("this contractor already has an active bid on this job; edit or withdraw it instead")
        bid_id = _new_id("bid")
        now = config.now_iso()
        conn.execute(
            "INSERT INTO bids(bid_id, job_id, contractor_profile_id, amount_aed, currency, duration_days, "
            "note, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (bid_id, job_id, contractor_profile, normalized["amount_aed"], normalized["currency"],
             normalized["duration_days"], normalized["note"], now, now),
        )
        bid = _fetch_bid(conn, bid_id)
        reply = _bid_out(conn, bid)
        audit_mod.append(conn, user, "bid.created", "bid", bid_id, before=None, after=reply)
        customer_user_id = rbac.profile_user_id(conn, job["customer_profile_id"])
        job_dict = dict(job)
    # Attempt the customer's 'bid received' email; its real result is recorded.
    if customer_user_id:
        notifications.send_bid_received(job_dict, reply, customer_user_id, contractor_name)
    return reply


@router.get("/v1/jobs/{job_id}/bids")
def list_job_bids(job_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise not_found("job")
        is_admin = rbac.is_admin(user)
        customer_profile = security.party_id(user, "customer")
        contractor_profile = security.party_id(user, "contractor")
        own_bid_exists = False
        if contractor_profile:
            own_bid_exists = conn.execute(
                "SELECT 1 FROM bids WHERE job_id=? AND contractor_profile_id=? LIMIT 1",
                (job_id, contractor_profile),
            ).fetchone() is not None
        visible = rbac.can_view_job(conn, user, job) or own_bid_exists
        if not visible:
            raise not_found("job")
        if is_admin:
            rbac.audit_admin_override(conn, user, "job", job_id, "list_bids")
            rows = conn.execute(
                "SELECT * FROM bids WHERE job_id=? ORDER BY created_at ASC, bid_id ASC", (job_id,)
            ).fetchall()
            return [_bid_out(conn, row) for row in bidding_adapter.rank_offers(rows)]
        if customer_profile and job["customer_profile_id"] == customer_profile:
            rows = conn.execute(
                "SELECT * FROM bids WHERE job_id=? ORDER BY created_at ASC, bid_id ASC", (job_id,)
            ).fetchall()
            return [_bid_out(conn, row) for row in bidding_adapter.rank_offers(rows)]
        if contractor_profile:
            rows = conn.execute(
                "SELECT * FROM bids WHERE job_id=? AND contractor_profile_id=? "
                "ORDER BY created_at ASC, bid_id ASC", (job_id, contractor_profile)
            ).fetchall()
            return [_bid_out(conn, row) for row in rows]
        raise not_found("job")


@router.patch("/v1/bids/{bid_id}")
async def edit_bid(bid_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["amount_aed", "currency"])
    with db.transaction() as conn:
        bid = _fetch_bid(conn, bid_id)
        if not bid:
            raise not_found("bid")
        contractor_profile = security.party_id(user, "contractor")
        if not contractor_profile or bid["contractor_profile_id"] != contractor_profile:
            if rbac.is_admin(user):
                raise forbidden("only the bidding contractor may edit a bid")
            raise not_found("bid")
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (bid["job_id"],)).fetchone()
        if not job or job["status"] != "open":
            raise conflict("bids can only be edited while the job is open")
        if bid["status"] != "active":
            raise conflict(f"bid is {bid['status']}; only an active bid can be edited")
        normalized = bidding_adapter.validate_bid(data, existing=dict(bid))
        before = _bid_out(conn, bid)
        conn.execute(
            "UPDATE bids SET amount_aed=?, currency=?, duration_days=?, note=?, updated_at=? WHERE bid_id=?",
            (normalized["amount_aed"], normalized["currency"], normalized["duration_days"],
             normalized["note"], config.now_iso(), bid_id),
        )
        updated = _fetch_bid(conn, bid_id)
        after = _bid_out(conn, updated)
        audit_mod.append(conn, user, "bid.updated", "bid", bid_id, before=before, after=after)
    return after


@router.delete("/v1/bids/{bid_id}")
def withdraw_bid(bid_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        bid = _fetch_bid(conn, bid_id)
        if not bid:
            raise not_found("bid")
        contractor_profile = security.party_id(user, "contractor")
        if not contractor_profile or bid["contractor_profile_id"] != contractor_profile:
            if rbac.is_admin(user):
                raise forbidden("only the bidding contractor may withdraw a bid")
            raise not_found("bid")
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (bid["job_id"],)).fetchone()
        if not job or job["status"] != "open":
            raise conflict("bids can only be withdrawn while the job is open")
        if bid["status"] != "active":
            raise conflict(f"bid is {bid['status']}; only an active bid can be withdrawn")
        conn.execute("UPDATE bids SET status='withdrawn', updated_at=? WHERE bid_id=?",
                     (config.now_iso(), bid_id))
        audit_mod.append(conn, user, "bid.withdrawn", "bid", bid_id,
                         before={"status": "active"}, after={"status": "withdrawn"})
    return {"bid_id": bid_id, "status": "withdrawn"}


@router.get("/v1/bids")
def list_bids(request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "bid", "*", "list")
        rows = rbac.visible_bids(conn, user)
        return [_bid_out(conn, row) for row in rows]
