"""Hand-out, hire read and list, return, return condition, settlement, close,
lost close, owed payment and write-off.

One transaction per check-and-write: hand-out checks deposit, ID photo, repair,
open hire and live booking, snapshots price and deposit, stores condition and
photos, issues the agreement and queues the notice.  Close requires return
condition and photos, decided damages and waivers and settlement, then locks.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app import audit_log, board, clock, db, documents, files_store, money, notify, security
from app.security import CurrentUser, get_current_user

router = APIRouter()

HIRE_STATUSES = ("out", "awaiting_check", "returned", "settled", "closed", "closed_lost")


def _currency() -> str:
    try:
        return money.currency()
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")


def _hire_or_404(database, shop_id: str, hire_id: str) -> dict:
    row = db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if row is None:
        raise HTTPException(status_code=404, detail="hire not found")
    return row


def hire_out(database, shop_id: str, snapshot: dict) -> dict:
    hire = snapshot["hire"]
    effective = snapshot["effective"]
    figures = snapshot["figures"]
    customer = db.one(database, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
    tool = db.one(database, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
    notice_state, notice_error = notify.latest_state(database, shop_id, hire["hire_id"], kind="handout")
    hand_out_photos = database.read("hire_photos", {"shop_id": shop_id, "hire_id": hire["hire_id"], "phase": "handout"}, order="id")
    return_photos = database.read("hire_photos", {"shop_id": shop_id, "hire_id": hire["hire_id"], "phase": "return"}, order="id")
    return {
        "hire_id": hire["hire_id"],
        "reference": hire.get("reference"),
        "booking_id": hire.get("booking_id"),
        "customer_id": hire["customer_id"],
        "customer_name": customer.get("name") or "",
        "tool_id": hire["tool_id"],
        "tool_number": tool.get("number") or "",
        "status": hire.get("status"),
        "hand_out_date": effective["hand_out_date"],
        "due_date": effective["due_date"],
        "return_date": effective.get("return_date"),
        "hand_out_condition": effective.get("hand_out_condition") or "",
        "return_condition": effective.get("return_condition") or "",
        "hand_out_photo_file_id": hand_out_photos[-1]["file_id"] if hand_out_photos else None,
        "return_photo_file_id": return_photos[-1]["file_id"] if return_photos else None,
        "daily_price": money.fmt(effective["daily_price"]),
        "currency": hire.get("currency") or money.currency(),
        "deposit_taken_amount": money.fmt(effective["deposit_taken_amount"]),
        "total_charges": money.fmt(figures["total_charges"]),
        "hire_days": figures["hire_days"],
        "hire_net": money.fmt(figures["hire_net"]),
        "hire_vat": money.fmt(figures["hire_vat"]),
        "hire_total": money.fmt(figures["hire_total"]),
        "late_days": figures["late_days"],
        "late_fee_net": money.fmt(figures["late_fee_net"]),
        "late_fee_vat": money.fmt(figures["late_fee_vat"]),
        "late_fee_total": money.fmt(figures["late_fee_total"]),
        "waived_amount": money.fmt(figures["waived_amount"]),
        "damage_total": money.fmt(figures["damage_total"]),
        "deposit_refund_due": money.fmt(figures["deposit_refund_due"]),
        "deposit_refunded_amount": money.fmt(figures["deposit_refunded_amount"]),
        "owed_amount": money.fmt(figures["owed_amount"]),
        "owed_remaining": money.fmt(figures["owed_remaining"]),
        "notification_state": notice_state,
        "closed_at": hire.get("closed_at"),
        # Extra context for the desk page and audit:
        "lost_date": hire.get("lost_date"),
        "lost_reason": hire.get("lost_reason"),
        "notification_error": notice_error,
        "settlement_id": hire.get("settlement_id"),
        "agreement_document_id": hire.get("agreement_document_id"),
        "receipt_document_id": hire.get("receipt_document_id"),
        "paid_amount": money.fmt(snapshot["paid"]),
        "written_off_amount": money.fmt(snapshot["written_off"]),
    }


def _public_token(db_handle, shop_id: str, hire_id: str, document_id: str, email: str | None) -> str:
    token = secrets.token_urlsafe(32)
    now = clock.now_utc()
    db_handle.insert(
        "public_document_tokens",
        {
            "token_id": db.new_id("tok"),
            "shop_id": shop_id,
            "hire_id": hire_id,
            "document_id": document_id,
            "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "doc_type": "agreement",
            "issued_to_email": email,
            "created_at": now,
            "expires_at": now + timedelta(days=7),
            "used_at": None,
        },
    )
    return token


def _pick_upload(form, field: str):
    value = form.get(field)
    if value is None or not hasattr(value, "read"):
        return None
    return value


@router.post("/api/bookings/{booking_id}/hand-out", status_code=201)
async def hand_out(booking_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    condition_note = security.required_text(data, "condition_note")
    photo = _pick_upload(form, "photo")
    photo_extra = _pick_upload(form, "photo_extra")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    photo_bytes = await photo.read()
    if not photo_bytes:
        raise security.unprocessable("Field 'photo' is required")
    extra_bytes = None
    if photo_extra is not None:
        extra_bytes = await photo_extra.read() or None
    currency = _currency()
    today = clock.today()
    hire_id = db.new_id("hire")
    ref_code = f"HR-{hire_id[-6:].upper()}"
    stored_main = files_store.store_bytes(shop_id, photo_bytes, getattr(photo, "filename", "handout-photo"), {"hire_id": hire_id})
    stored_extra = None
    if extra_bytes:
        stored_extra = files_store.store_bytes(shop_id, extra_bytes, getattr(photo_extra, "filename", "handout-photo-2"), {"hire_id": hire_id})

    def write(t):
        booking = db.one(t, "bookings", {"shop_id": shop_id, "booking_id": booking_id})
        if booking is None:
            raise HTTPException(status_code=404, detail="booking not found")
        existing_id = booking.get("hire_id")
        if booking.get("status") == "handed_out" or existing_id:
            existing = db.one(t, "hires", {"shop_id": shop_id, "hire_id": existing_id}) if existing_id else None
            state = (existing or {}).get("status") or "out"
            raise HTTPException(
                status_code=409,
                detail=f"this booking was already handed out; the hire {existing_id or ''} is {state} (already out)",
            )
        blockers = board.handout_blockers(t, shop_id, booking, today)
        if not blockers["can_hand_out"]:
            raise HTTPException(status_code=409, detail=blockers["block_reason"])
        tool = db.one(t, "tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]})
        if tool is None:
            raise HTTPException(status_code=404, detail="tool not found")
        customer = db.one(t, "customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}) or {}
        reference = db.next_reference(t, "hires", shop_id, "hire_id", "HR")
        now = clock.now_utc()
        row = {
            "hire_id": hire_id,
            "shop_id": shop_id,
            "reference": reference,
            "booking_id": booking_id,
            "customer_id": booking["customer_id"],
            "tool_id": booking["tool_id"],
            "status": "out",
            "hand_out_date": today,
            "due_date": booking["to_date"],
            "daily_price": money.dec(tool.get("daily_price")),
            "deposit_taken_amount": money.dec(booking.get("deposit_taken_amount")),
            "currency": currency,
            "hand_out_condition": condition_note,
            "return_condition": None,
            "return_date": None,
            "return_note": None,
            "lost_date": None,
            "lost_reason": None,
            "handed_out_by": user.user_id,
            "hand_out_at": now,
            "returned_by": None,
            "returned_at": None,
            "condition_by": None,
            "condition_at": None,
            "settlement_id": None,
            "closed_at": None,
            "closed_by": None,
            "agreement_document_id": None,
            "receipt_document_id": None,
            "created_at": now,
            "updated_at": now,
        }
        t.insert("hires", row)
        for stored in [stored_main, stored_extra]:
            if not stored:
                continue
            t.insert(
                "hire_photos",
                {
                    "photo_id": db.new_id("hph"),
                    "shop_id": shop_id,
                    "hire_id": hire_id,
                    "phase": "handout",
                    "file_id": stored["file_id"],
                    "filename": stored["filename"],
                    "content_type": stored["content_type"],
                    "kind": stored["kind"],
                    "is_image": stored["is_image"],
                    "size": stored["size"],
                    "sha256": stored["sha256"],
                    "uploaded_by": user.user_id,
                    "uploaded_at": now,
                },
            )
        t.update(
            "bookings",
            {"status": "handed_out", "hire_id": hire_id, "updated_at": now},
            {"shop_id": shop_id, "booking_id": booking_id},
        )
        doc = documents.issue_agreement(t, shop_id, hire_id, user.user_id, user.name)
        t.update("hires", {"agreement_document_id": doc["document_id"]}, {"shop_id": shop_id, "hire_id": hire_id})
        email = customer.get("email")
        token = _public_token(t, shop_id, hire_id, doc["document_id"], email) if notify.looks_like_email(email) else None
        due_text = booking["to_date"].isoformat()
        deposit_text = money.fmt(booking.get("deposit_taken_amount"))
        link = notify.public_document_link(token) if token else f"{notify.config.public_url()}/"
        subject, body = notify.hand_out_message(
            tool_number=tool.get("number") or "",
            due_date=due_text,
            deposit_amount=deposit_text,
            currency=currency,
            link=link,
        )
        notice_id = notify.queue_notice(
            t,
            shop_id=shop_id,
            kind="handout",
            message=body,
            subject=subject,
            recipient=email,
            hire_id=hire_id,
            booking_id=booking_id,
        )
        return reference, doc, notice_id

    try:
        reference, doc, notice_id = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another change was in the way; the booking now stands as shown")
    notice_row = notify.attempt_send(shop_id, notice_id)
    notification_state = (notice_row or {}).get("state") or "waiting"
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.handed_out",
        "hire",
        hire_id,
        {"reference": reference, "booking_id": booking_id, "condition": condition_note},
    )
    database = db.get_db()
    snapshot = db.hire_snapshot(database, shop_id, hire_id)
    hire = snapshot["hire"]
    return {
        "hire_id": hire_id,
        "reference": hire.get("reference") or reference,
        "booking_id": booking_id,
        "customer_id": hire["customer_id"],
        "tool_id": hire["tool_id"],
        "status": "out",
        "hand_out_date": hire["hand_out_date"],
        "due_date": hire["due_date"],
        "daily_price": money.fmt(hire["daily_price"]),
        "deposit_taken_amount": money.fmt(hire["deposit_taken_amount"]),
        "currency": currency,
        "agreement_document_id": doc["document_id"],
        "notification_state": notification_state,
    }


@router.get("/api/hires")
def list_hires(status: str | None = None, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    chosen = None
    if status is not None and str(status).strip():
        chosen = security.fixed_choice(status, "status", HIRE_STATUSES)
    database = db.get_db()
    out = []
    for row in database.read("hires", {"shop_id": shop_id}, order="id"):
        if chosen and row.get("status") != chosen:
            continue
        snapshot = db.hire_snapshot(database, shop_id, row["hire_id"])
        if snapshot is not None:
            out.append(hire_out(database, shop_id, snapshot))
    return {"hires": out, "count": len(out)}


@router.get("/api/hires/{hire_id}")
def read_hire(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    snapshot = db.hire_snapshot(database, shop_id, hire_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="hire not found")
    return hire_out(database, shop_id, snapshot)


@router.post("/api/hires/{hire_id}/return")
def record_return(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    return_date = security.date_field(payload.get("return_date"), "return_date")
    note = security.optional_text(payload, "note")
    today = clock.today()
    if return_date > today:
        raise security.unprocessable("Field 'return_date' cannot be in the future")

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") != "out":
            raise HTTPException(status_code=409, detail=f"a return cannot be recorded now: the hire is {hire.get('status')}")
        hand_out = snapshot["effective"]["hand_out_date"]
        if hand_out is not None and return_date < hand_out:
            raise security.unprocessable("Field 'return_date' cannot be before the hand-out date")
        now = clock.now_utc()
        if not db.one(t, "returns", {"shop_id": shop_id, "hire_id": hire_id}):
            t.insert(
                "returns",
                {
                    "return_id": db.new_id("ret"),
                    "shop_id": shop_id,
                    "hire_id": hire_id,
                    "return_date": return_date,
                    "note": note,
                    "recorded_by": user.user_id,
                    "recorded_at": now,
                },
            )
        t.update(
            "hires",
            {"status": "awaiting_check", "return_date": return_date, "return_note": note, "returned_by": user.user_id, "returned_at": now, "updated_at": now},
            {"shop_id": shop_id, "hire_id": hire_id},
        )
        return return_date

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another return change was in the way; the hire now stands as shown")
    audit_log.record(shop_id, user.user_id, "hire.returned", "hire", hire_id, {"return_date": return_date.isoformat()})
    return {"hire_id": hire_id, "status": "awaiting_check", "return_date": return_date}


@router.post("/api/hires/{hire_id}/condition")
async def record_condition(hire_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "conditions.write")
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    condition_note = security.required_text(data, "condition_note")
    photo = _pick_upload(form, "photo")
    photo_extra = _pick_upload(form, "photo_extra")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    photo_bytes = await photo.read()
    if not photo_bytes:
        raise security.unprocessable("Field 'photo' is required")
    extra_bytes = None
    if photo_extra is not None:
        extra_bytes = await photo_extra.read() or None
    stored_main = files_store.store_bytes(shop_id, photo_bytes, getattr(photo, "filename", "return-photo"), {"hire_id": hire_id})
    stored_extra = None
    if extra_bytes:
        stored_extra = files_store.store_bytes(shop_id, extra_bytes, getattr(photo_extra, "filename", "return-photo-2"), {"hire_id": hire_id})

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") != "awaiting_check":
            if hire.get("status") == "out":
                raise HTTPException(status_code=409, detail="the return has not been recorded yet; record the return first")
            raise HTTPException(status_code=409, detail=f"a return condition cannot be recorded now: the hire is {hire.get('status')}")
        now = clock.now_utc()
        ret = db.one(t, "returns", {"shop_id": shop_id, "hire_id": hire_id})
        return_id = ret["return_id"] if ret else None
        for stored in [stored_main, stored_extra]:
            if not stored:
                continue
            t.insert(
                "hire_photos",
                {
                    "photo_id": db.new_id("hph"),
                    "shop_id": shop_id,
                    "hire_id": hire_id,
                    "phase": "return",
                    "file_id": stored["file_id"],
                    "filename": stored["filename"],
                    "content_type": stored["content_type"],
                    "kind": stored["kind"],
                    "is_image": stored["is_image"],
                    "size": stored["size"],
                    "sha256": stored["sha256"],
                    "uploaded_by": user.user_id,
                    "uploaded_at": now,
                },
            )
            if return_id:
                t.insert(
                    "return_photos",
                    {
                        "photo_id": db.new_id("rph"),
                        "shop_id": shop_id,
                        "return_id": return_id,
                        "hire_id": hire_id,
                        "file_id": stored["file_id"],
                        "filename": stored["filename"],
                        "content_type": stored["content_type"],
                        "kind": stored["kind"],
                        "is_image": stored["is_image"],
                        "size": stored["size"],
                        "sha256": stored["sha256"],
                        "uploaded_by": user.user_id,
                        "uploaded_at": now,
                    },
                )
        t.update(
            "hires",
            {
                "status": "returned",
                "return_condition": condition_note,
                "condition_by": user.user_id,
                "condition_at": now,
                "updated_at": now,
            },
            {"shop_id": shop_id, "hire_id": hire_id},
        )
        return condition_note

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another condition change was in the way; the hire now stands as shown")
    audit_log.record(shop_id, user.user_id, "hire.condition_recorded", "hire", hire_id, {"condition": condition_note})
    return {
        "hire_id": hire_id,
        "status": "returned",
        "return_condition": condition_note,
        "return_photo_file_id": stored_main["file_id"],
    }


def _condition_correction(hire_id: str, payload: dict, user: CurrentUser, field: str):
    shop_id = security.require_permission(user, "conditions.write")
    new_condition = security.required_text(payload, "new_condition")
    reason = security.required_text(payload, "reason")

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="this hire is closed; only the hire corrections route applies now")
        effective = snapshot["effective"]
        old_value = effective.get(field)
        if field == "return_condition" and hire.get("status") == "out":
            raise HTTPException(status_code=409, detail="the return has not been recorded yet")
        if old_value == new_condition:
            raise security.unprocessable("Field 'new_condition' is the same as the old value; a correction needs a new value")
        now = clock.now_utc()
        for old in t.read("corrections", {"shop_id": shop_id, "hire_id": hire_id, "record_type": "hire", "field": field}, order="id"):
            if old.get("status") == "effective":
                t.update("corrections", {"status": "superseded"}, {"shop_id": shop_id, "correction_id": old["correction_id"]})
        version = t.count("corrections", {"shop_id": shop_id, "hire_id": hire_id, "record_type": "hire", "field": field}) + 1
        correction_id = db.new_id("cor")
        t.insert(
            "corrections",
            {
                "correction_id": correction_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "damage_id": None,
                "booking_id": None,
                "record_type": "hire",
                "record_id": hire_id,
                "field": field,
                "old_value": old_value or "",
                "new_value": new_condition,
                "reason": reason,
                "status": "effective",
                "corrected_by": user.user_id,
                "corrected_at": now,
                "created_at": now,
                "version": version,
                "source": "condition_correction",
            },
        )
        return correction_id, old_value, hire.get("status")

    try:
        correction_id, old_value, status = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another correction was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.condition_corrected",
        "hire",
        hire_id,
        {"field": field, "old": old_value, "new": new_condition, "reason": reason, "correction_id": correction_id},
    )
    out = {"hire_id": hire_id, "status": status, "correction_id": correction_id}
    if field == "return_condition":
        out["return_condition"] = new_condition
    else:
        out["hand_out_condition"] = new_condition
    return out


@router.post("/api/hires/{hire_id}/return-condition/correct")
def correct_return_condition(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    return _condition_correction(hire_id, payload, user, "return_condition")


@router.post("/api/hires/{hire_id}/handout-condition/correct")
def correct_handout_condition(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    return _condition_correction(hire_id, payload, user, "hand_out_condition")


@router.post("/api/hires/{hire_id}/settle")
def settle_hire(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    currency = _currency()

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        status = hire.get("status")
        if status in ("settled", "closed", "closed_lost"):
            settlement = snapshot.get("settlement") or {}
            raise HTTPException(
                status_code=409,
                detail=(
                    "the deposit was already returned once: "
                    f"{money.fmt(settlement.get('deposit_refunded_amount') or '0.00')} {currency} was recorded as returned "
                    f"on settlement {settlement.get('settlement_id') or ''}"
                ),
            )
        if status != "returned":
            raise HTTPException(
                status_code=409,
                detail=f"the tool is not recorded back with its return condition yet; the hire is {status}",
            )
        pending_damage = [d for d in snapshot["damages"] if d.get("status") == "pending"]
        if pending_damage:
            raise HTTPException(status_code=409, detail="a damage charge is still pending the manager's approval")
        pending_waiver = [w for w in t.read("waiver_requests", {"shop_id": shop_id, "hire_id": hire_id}) if w.get("status") == "pending"]
        if pending_waiver:
            raise HTTPException(status_code=409, detail="a waiver request is still pending the manager's decision")
        # The gate holds the approval that was used; confirm it for every approved decision that went through the gate.
        for damage in snapshot["damages"]:
            if damage.get("status") != "approved" or damage.get("self_approved"):
                continue
            versions = t.read("damage_versions", {"shop_id": shop_id, "damage_id": damage["damage_id"]}, order="id")
            current = next((v for v in reversed(versions) if v.get("version") == damage.get("version")), None)
            if current and current.get("gate_request_id") and not approvals_require_approved(shop_id, "damage_cost", f"{damage['damage_id']}:v{damage['version']}"):
                raise HTTPException(status_code=409, detail="a damage approval is not current; the manager must approve it again")
        waiver = snapshot.get("waiver")
        if waiver and not waiver.get("self_approved"):
            if not approvals_require_approved(shop_id, "late_fee_waiver", waiver["waiver_id"]):
                raise HTTPException(status_code=409, detail="the waiver approval is not current; the manager must approve it again")
        figures = snapshot["figures"]
        now = clock.now_utc()
        settlement_id = db.new_id("set")
        row = {
            "settlement_id": settlement_id,
            "shop_id": shop_id,
            "hire_id": hire_id,
            "status": "settled",
            "hire_net": figures["hire_net"],
            "hire_vat": figures["hire_vat"],
            "hire_total": figures["hire_total"],
            "late_days": figures["late_days"],
            "late_fee_net": figures["late_fee_net"],
            "late_fee_vat": figures["late_fee_vat"],
            "late_fee_total": figures["late_fee_total"],
            "waived_amount": figures["waived_amount"],
            "damage_total": figures["damage_total"],
            "total_charges": figures["total_charges"],
            "deposit_taken_amount": figures["deposit_taken_amount"],
            "deposit_refund_due": figures["deposit_refund_due"],
            "deposit_refunded_amount": figures["deposit_refund_due"],
            "owed_amount": figures["owed_amount"],
            "currency": currency,
            "created_by": user.user_id,
            "created_at": now,
        }
        t.insert("settlements", row)
        t.update(
            "hires",
            {"status": "settled", "settlement_id": settlement_id, "updated_at": now},
            {"shop_id": shop_id, "hire_id": hire_id},
        )
        return row

    try:
        row = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another settlement was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "settlement.made",
        "hire",
        hire_id,
        {
            "settlement_id": row["settlement_id"],
            "total_charges": money.fmt(row["total_charges"]),
            "deposit_refunded": money.fmt(row["deposit_refunded_amount"]),
            "owed": money.fmt(row["owed_amount"]),
        },
    )
    return {
        "settlement_id": row["settlement_id"],
        "hire_id": hire_id,
        "status": "settled",
        "hire_net": money.fmt(row["hire_net"]),
        "hire_vat": money.fmt(row["hire_vat"]),
        "hire_total": money.fmt(row["hire_total"]),
        "late_fee_net": money.fmt(row["late_fee_net"]),
        "late_fee_vat": money.fmt(row["late_fee_vat"]),
        "late_fee_total": money.fmt(row["late_fee_total"]),
        "waived_amount": money.fmt(row["waived_amount"]),
        "damage_total": money.fmt(row["damage_total"]),
        "total_charges": money.fmt(row["total_charges"]),
        "deposit_taken_amount": money.fmt(row["deposit_taken_amount"]),
        "deposit_refunded_amount": money.fmt(row["deposit_refunded_amount"]),
        "owed_amount": money.fmt(row["owed_amount"]),
        "currency": row["currency"],
        "money_note": "HireDesk records deposits and repayments and does not hold or move money.",
    }


def approvals_require_approved(shop_id: str, action_type: str, target_id: str) -> bool:
    from app import approvals

    return approvals.require_approved(shop_id, action_type, target_id)


@router.post("/api/hires/{hire_id}/close")
def close_hire(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        status = hire.get("status")
        if status in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail=f"this hire is already {status}")
        if status != "settled":
            raise HTTPException(status_code=409, detail="the hire must be returned, checked, settled and then closed")
        effective = snapshot["effective"]
        if not (effective.get("return_condition") or "").strip():
            raise HTTPException(status_code=409, detail="the condition at return is required before closing")
        return_photos = t.read("hire_photos", {"shop_id": shop_id, "hire_id": hire_id, "phase": "return"})
        if not return_photos:
            raise HTTPException(status_code=409, detail="a photo of the return condition is required before closing")
        if any(d.get("status") == "pending" for d in snapshot["damages"]):
            raise HTTPException(status_code=409, detail="a damage charge is still pending the manager's approval")
        if any(w.get("status") == "pending" for w in t.read("waiver_requests", {"shop_id": shop_id, "hire_id": hire_id})):
            raise HTTPException(status_code=409, detail="a waiver request is still pending the manager's decision")
        if snapshot.get("settlement") is None:
            raise HTTPException(status_code=409, detail="the deposit must be settled before closing")
        now = clock.now_utc()
        doc = documents.issue_receipt(t, shop_id, hire_id, user.user_id, user.name)
        t.update(
            "hires",
            {"status": "closed", "closed_at": now, "closed_by": user.user_id, "receipt_document_id": doc["document_id"], "updated_at": now},
            {"shop_id": shop_id, "hire_id": hire_id},
        )
        return now, doc["document_id"], snapshot["figures"]["owed_amount"]

    try:
        closed_at, receipt_id, owed = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another close was in the way; the hire now stands as shown")
    audit_log.record(shop_id, user.user_id, "hire.closed", "hire", hire_id, {"receipt_document_id": receipt_id, "owed": money.fmt(owed)})
    return {
        "hire_id": hire_id,
        "status": "closed",
        "closed_at": closed_at,
        "receipt_document_id": receipt_id,
        "owed_amount": money.fmt(owed),
    }


@router.post("/api/hires/{hire_id}/close-lost")
def close_lost(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    lost_date = security.date_field(payload.get("lost_date"), "lost_date")
    reason = security.required_text(payload, "reason")
    today = clock.today()
    if lost_date > today:
        raise security.unprocessable("Field 'lost_date' cannot be in the future")
    currency = _currency()

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        status = hire.get("status")
        if status not in ("out",):
            raise HTTPException(status_code=409, detail=f"a lost close needs an unreturned hire; this one is {status}")
        effective = snapshot["effective"]
        if effective["hand_out_date"] is not None and lost_date < effective["hand_out_date"]:
            raise security.unprocessable("Field 'lost_date' cannot be before the hand-out date")
        figures = money.hire_figures(
            hand_out_date=effective["hand_out_date"],
            due_date=effective["due_date"],
            daily_price=effective["daily_price"],
            deposit_taken=effective["deposit_taken_amount"],
            return_date=None,
            status="closed_lost",
            lost_date=lost_date,
            today=today,
            waiver_requested=money.dec(snapshot["waiver"].get("waived_amount")) if snapshot.get("waiver") else None,
            damage_total=snapshot["damage_total"],
            settlement=None,
            owed_paid=money.ZERO,
            owed_written_off=money.ZERO,
        )
        now = clock.now_utc()
        settlement_id = db.new_id("set")
        t.insert(
            "settlements",
            {
                "settlement_id": settlement_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "status": "closed_lost",
                "hire_net": figures["hire_net"],
                "hire_vat": figures["hire_vat"],
                "hire_total": figures["hire_total"],
                "late_days": figures["late_days"],
                "late_fee_net": figures["late_fee_net"],
                "late_fee_vat": figures["late_fee_vat"],
                "late_fee_total": figures["late_fee_total"],
                "waived_amount": figures["waived_amount"],
                "damage_total": figures["damage_total"],
                "total_charges": figures["total_charges"],
                "deposit_taken_amount": figures["deposit_taken_amount"],
                "deposit_refund_due": figures["deposit_refund_due"],
                "deposit_refunded_amount": figures["deposit_refund_due"],
                "owed_amount": figures["owed_amount"],
                "currency": currency,
                "created_by": user.user_id,
                "created_at": now,
            },
        )
        t.update(
            "hires",
            {
                "status": "closed_lost",
                "lost_date": lost_date,
                "lost_reason": reason,
                "settlement_id": settlement_id,
                "closed_at": now,
                "closed_by": user.user_id,
                "updated_at": now,
            },
            {"shop_id": shop_id, "hire_id": hire_id},
        )
        t.update(
            "tools",
            {
                "status": "retired",
                "retired_at": now,
                "retire_reason": f"Lost on {lost_date.isoformat()}: {reason}",
                "current_repair_id": None,
                "repair_state": "out_of_repair",
                "updated_at": now,
            },
            {"shop_id": shop_id, "tool_id": hire["tool_id"]},
        )
        doc = documents.issue_receipt(t, shop_id, hire_id, user.user_id, user.name)
        t.update("hires", {"receipt_document_id": doc["document_id"]}, {"shop_id": shop_id, "hire_id": hire_id})
        return figures["owed_amount"], figures["deposit_refund_due"], doc["document_id"], now

    try:
        owed, refunded, receipt_id, now = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another close was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.closed_lost",
        "hire",
        hire_id,
        {"lost_date": lost_date.isoformat(), "reason": reason, "owed": money.fmt(owed)},
    )
    return {
        "hire_id": hire_id,
        "status": "closed_lost",
        "lost_date": lost_date,
        "owed_amount": money.fmt(owed),
        "deposit_refunded_amount": money.fmt(refunded),
        "tool_status": "retired",
        "receipt_document_id": receipt_id,
    }


@router.post("/api/hires/{hire_id}/owed-payments")
def record_owed_payment(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    amount = security.money_field(payload.get("amount"), "amount")
    note = security.optional_text(payload, "note")
    currency = _currency()

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") not in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="only a closed hire can take a payment of what is owed")
        figures = snapshot["figures"]
        owed = figures["owed_amount"]
        remaining = figures["owed_remaining"]
        if owed <= money.ZERO:
            raise HTTPException(status_code=409, detail="nothing is owed on this hire")
        if remaining <= money.ZERO:
            raise HTTPException(status_code=409, detail="the amount owed on this hire is already paid or written off")
        if amount > remaining:
            raise HTTPException(
                status_code=422,
                detail=f"Field 'amount' exceeds the owed remaining balance of {money.fmt(remaining)} {currency}",
            )
        new_remaining = (remaining - amount).quantize(money.TWO)
        if new_remaining < money.ZERO:
            new_remaining = money.ZERO
        now = clock.now_utc()
        payment_id = db.new_id("pay")
        t.insert(
            "owed_payments",
            {
                "payment_id": payment_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "amount": amount,
                "note": note,
                "recorded_by": user.user_id,
                "recorded_at": now,
                "currency": currency,
            },
        )
        return payment_id, new_remaining

    try:
        payment_id, new_remaining = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another payment was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.owed_payment_recorded",
        "hire",
        hire_id,
        {"payment_id": payment_id, "amount": str(amount), "owed_remaining": money.fmt(new_remaining)},
    )
    return {
        "payment_id": payment_id,
        "hire_id": hire_id,
        "paid_amount": money.fmt(amount),
        "owed_remaining": money.fmt(new_remaining),
        "currency": currency,
    }


@router.post("/api/hires/{hire_id}/owed-write-off")
def write_off_owed(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    reason = security.required_text(payload, "reason")
    currency = _currency()

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") not in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="only a closed hire can have an owed amount written off")
        remaining = snapshot["figures"]["owed_remaining"]
        if remaining <= money.ZERO:
            raise HTTPException(status_code=409, detail="nothing is owed on this hire to write off")
        now = clock.now_utc()
        write_off_id = db.new_id("wro")
        t.insert(
            "write_offs",
            {
                "write_off_id": write_off_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "amount": remaining,
                "reason": reason,
                "written_by": user.user_id,
                "written_at": now,
                "currency": currency,
            },
        )
        return remaining

    try:
        written_off = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another change was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.owed_written_off",
        "hire",
        hire_id,
        {"amount": money.fmt(written_off), "reason": reason},
    )
    return {"hire_id": hire_id, "written_off_amount": money.fmt(written_off), "owed_remaining": "0.00"}
