"""Counter staff or manager requests a waiver of any positive amount with
reason; lists waivers; the manager approves or refuses.  Approval applies the
lesser of the approved requested amount and the late net standing at approval
and settlement, records applied 0.00 when late net is 0.00, and a refusal
keeps the full fee.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from app import approvals, audit_log, clock, db, money, security
from app.routes_damages import other_manager_exists
from app.security import CurrentUser, get_current_user

router = APIRouter()


def _currency() -> str:
    try:
        return money.currency()
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")


def _waiver_or_404(database, shop_id: str, waiver_id: str) -> dict:
    row = db.one(database, "waiver_requests", {"shop_id": shop_id, "waiver_id": waiver_id})
    if row is None:
        raise HTTPException(status_code=404, detail="waiver request not found")
    return row


def _waiver_out(row: dict) -> dict:
    return {
        "waiver_id": row["waiver_id"],
        "hire_id": row["hire_id"],
        "status": row.get("status"),
        "waived_amount": money.fmt(row.get("waived_amount")),
        "currency": _currency(),
        "reason": row.get("reason"),
        "requested_by": row.get("requested_by"),
        "requested_at": row.get("requested_at"),
        "approved_by": row.get("approved_by"),
        "approved_at": row.get("approved_at"),
        "self_approved": row.get("self_approved"),
        "applied_amount": money.fmt(row.get("applied_amount")) if row.get("applied_amount") is not None else None,
        "refused_by": row.get("refused_by"),
        "refused_at": row.get("refused_at"),
        "refuse_reason": row.get("refuse_reason"),
    }


def _current_late_net(database, shop_id: str, hire_id: str) -> money.Decimal:
    snapshot = db.hire_snapshot(database, shop_id, hire_id)
    if snapshot is None:
        return money.ZERO
    return snapshot["figures"]["late_fee_net"]


@router.post("/api/hires/{hire_id}/waiver-requests", status_code=201)
def request_waiver(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "waivers.request")
    amount = security.money_field(payload.get("waived_amount"), "waived_amount")
    reason = security.required_text(payload, "reason")
    currency = _currency()

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") in ("settled", "closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="a waiver cannot be requested once the hire is settled or closed")
        now = clock.now_utc()
        for old in t.read("waiver_requests", {"shop_id": shop_id, "hire_id": hire_id}, order="id"):
            if old.get("status") in ("pending", "approved"):
                t.update("waiver_requests", {"status": "superseded"}, {"shop_id": shop_id, "waiver_id": old["waiver_id"]})
        waiver_id = db.new_id("wvr")
        gate_id = None
        try:
            request = approvals.create_request(
                shop_id,
                "late_fee_waiver",
                waiver_id,
                user.user_id,
                {"hire_id": hire_id, "waived_amount": str(amount), "reason": reason},
            )
            gate_id = request.get("id")
        except approvals.ApprovalsRefused:
            gate_id = None
        row = {
            "waiver_id": waiver_id,
            "shop_id": shop_id,
            "hire_id": hire_id,
            "waived_amount": amount,
            "reason": reason,
            "status": "pending",
            "requested_by": user.user_id,
            "requested_at": now,
            "approved_by": None,
            "approved_at": None,
            "self_approved": None,
            "applied_amount": None,
            "refused_by": None,
            "refused_at": None,
            "refuse_reason": None,
            "gate_request_id": gate_id,
        }
        t.insert("waiver_requests", row)
        return row

    try:
        row = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another waiver change was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "waiver.requested",
        "waiver_request",
        row["waiver_id"],
        {"hire_id": hire_id, "waived_amount": money.fmt(amount), "reason": reason},
    )
    return {
        "waiver_id": row["waiver_id"],
        "hire_id": hire_id,
        "status": "pending",
        "waived_amount": money.fmt(amount),
        "currency": currency,
    }


@router.get("/api/hires/{hire_id}/waivers")
def list_waivers(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    if db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id}) is None:
        raise HTTPException(status_code=404, detail="hire not found")
    rows = database.read("waiver_requests", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    waivers = [_waiver_out(r) for r in rows]
    return {"waivers": waivers, "count": len(waivers)}


@router.post("/api/waivers/{waiver_id}/approve")
def approve_waiver(waiver_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    currency = _currency()

    def write(t):
        waiver = db.one(t, "waiver_requests", {"shop_id": shop_id, "waiver_id": waiver_id})
        if waiver is None:
            raise HTTPException(status_code=404, detail="waiver request not found")
        status = waiver.get("status")
        if status == "approved":
            raise HTTPException(status_code=409, detail="this waiver was already approved; a second press applies once")
        if status == "refused":
            raise HTTPException(status_code=409, detail="a refused waiver cannot be approved")
        if status == "superseded":
            raise HTTPException(status_code=409, detail="a newer waiver request stands in this one's place")
        if status != "pending":
            raise HTTPException(status_code=409, detail=f"this waiver is {status} and cannot be approved")
        hire = db.one(t, "hires", {"shop_id": shop_id, "hire_id": waiver["hire_id"]}) or {}
        if hire.get("status") in ("settled", "closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="the hire is already settled or closed; a waiver cannot change settled figures")
        own = waiver.get("requested_by") == user.user_id
        if own and other_manager_exists(t, shop_id, user.user_id):
            raise HTTPException(status_code=403, detail="you asked for this waiver; another active manager must approve it")
        self_approved = own
        if not self_approved:
            try:
                approvals.approve(shop_id, "late_fee_waiver", waiver_id, user.user_id, waiver.get("gate_request_id"))
            except approvals.ApprovalsRefused as exc:
                raise HTTPException(status_code=409, detail=exc.reason)
        late_net = _current_late_net(t, shop_id, waiver["hire_id"])
        applied = money.cap_waiver(money.dec(waiver.get("waived_amount")), late_net)
        now = clock.now_utc()
        t.update(
            "waiver_requests",
            {
                "status": "approved",
                "approved_by": user.user_id,
                "approved_at": now,
                "self_approved": self_approved,
                "applied_amount": applied,
            },
            {"shop_id": shop_id, "waiver_id": waiver_id},
        )
        return waiver, applied, self_approved

    try:
        waiver, applied, self_approved = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another waiver decision was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "waiver.approved",
        "waiver_request",
        waiver_id,
        {"hire_id": waiver["hire_id"], "waived_amount": money.fmt(waiver.get("waived_amount")), "applied_amount": money.fmt(applied), "self_approved": self_approved},
    )
    row = _waiver_or_404(db.get_db(), shop_id, waiver_id)
    return {
        "waiver_id": waiver_id,
        "status": "approved",
        "approved_by": user.user_id,
        "approved_at": row.get("approved_at"),
        "self_approved": self_approved,
        "applied_amount": money.fmt(applied),
        "currency": currency,
    }


@router.post("/api/waivers/{waiver_id}/refuse")
def refuse_waiver(waiver_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    reason = security.required_text(payload, "reason")

    def write(t):
        waiver = db.one(t, "waiver_requests", {"shop_id": shop_id, "waiver_id": waiver_id})
        if waiver is None:
            raise HTTPException(status_code=404, detail="waiver request not found")
        if waiver.get("status") != "pending":
            raise HTTPException(status_code=409, detail=f"this waiver is {waiver.get('status')} and cannot be refused")
        own = waiver.get("requested_by") == user.user_id
        if own and other_manager_exists(t, shop_id, user.user_id):
            raise HTTPException(status_code=403, detail="you asked for this waiver; another active manager must decide it")
        if not own:
            try:
                approvals.reject(shop_id, "late_fee_waiver", waiver_id, user.user_id, reason, waiver.get("gate_request_id"))
            except approvals.ApprovalsRefused:
                pass
        now = clock.now_utc()
        t.update(
            "waiver_requests",
            {"status": "refused", "refused_by": user.user_id, "refused_at": now, "refuse_reason": reason},
            {"shop_id": shop_id, "waiver_id": waiver_id},
        )
        return waiver

    try:
        waiver = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another waiver decision was in the way; the hire now stands as shown")
    audit_log.record(shop_id, user.user_id, "waiver.refused", "waiver_request", waiver_id, {"hire_id": waiver["hire_id"], "reason": reason})
    return {"waiver_id": waiver_id, "status": "refused", "reason": reason}
