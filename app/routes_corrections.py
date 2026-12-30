"""Append-only corrections of one named field with old and new values, who,
when and why.

Hire-field corrections take effect immediately and supersede earlier ones;
damage-cost and post-close damage corrections are pending_approval until the
manager approves them; reissued documents mark old versions superseded, and
post-close increases become owed without taking back a refund.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app import approvals, audit_log, clock, db, documents, files_store, money, security
from app.security import CurrentUser, get_current_user

router = APIRouter()

HIRE_FIELDS = (
    "hand_out_date",
    "due_date",
    "return_date",
    "daily_price",
    "deposit_taken_amount",
    "hand_out_condition",
    "return_condition",
)
DATE_FIELDS = ("hand_out_date", "due_date", "return_date")
AMOUNT_FIELDS = ("daily_price", "deposit_taken_amount")
TEXT_FIELDS = ("hand_out_condition", "return_condition")


def _active_managers(database, shop_id: str) -> int:
    return database.count("staff", {"shop_id": shop_id, "role": "manager", "status": "active"})


def _reissue_documents(t, shop_id: str, hire_id: str, user: CurrentUser) -> dict:
    hire = db.one(t, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if hire is None:
        return {}
    updated = {}
    if hire.get("agreement_document_id"):
        doc = documents.issue_agreement(t, shop_id, hire_id, user.user_id, user.name)
        updated["agreement_document_id"] = doc["document_id"]
    if hire.get("receipt_document_id") or hire.get("status") in ("closed", "closed_lost"):
        doc = documents.issue_receipt(t, shop_id, hire_id, user.user_id, user.name)
        updated["receipt_document_id"] = doc["document_id"]
    if updated:
        t.update("hires", {**updated, "updated_at": clock.now_utc()}, {"shop_id": shop_id, "hire_id": hire_id})
    return updated


@router.post("/api/hires/{hire_id}/corrections", status_code=201)
def correct_hire_field(hire_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.manage")
    field = security.fixed_choice(payload.get("field"), "field", HIRE_FIELDS)
    reason = security.required_text(payload, "reason")
    today = clock.today()

    if field in DATE_FIELDS:
        if payload.get("new_date") is None:
            raise security.unprocessable("Field 'new_date' is required")
        new_date = security.date_field(payload.get("new_date"), "new_date")
        new_value = new_date.isoformat()
    elif field in AMOUNT_FIELDS:
        if payload.get("new_amount") is None:
            raise security.unprocessable("Field 'new_amount' is required")
        new_amount = security.money_field(payload.get("new_amount"), "new_amount")
        new_value = money.fmt(new_amount)
    else:
        if payload.get("new_text") is None:
            raise security.unprocessable("Field 'new_text' is required")
        new_value = security.required_text(payload, "new_text", "new_text")

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        effective = snapshot["effective"]
        old_value = effective.get(field)
        if field in AMOUNT_FIELDS:
            old_text = money.fmt(old_value) if old_value is not None else "0.00"
        elif field in DATE_FIELDS:
            old_text = old_value.isoformat() if hasattr(old_value, "isoformat") and old_value is not None else (str(old_value) if old_value else "")
        else:
            old_text = old_value or ""
        if old_text == new_value:
            raise security.unprocessable(f"Field 'new_value' is the same as the old value of {field}; a correction needs a new value")
        # Validate the corrected figures against each other.
        if field == "hand_out_date":
            if new_date > today:
                raise security.unprocessable("Field 'new_date' cannot be in the future")
            if effective.get("due_date") is not None and new_date > effective["due_date"]:
                raise security.unprocessable("Field 'new_date' cannot be after the due date")
            if effective.get("return_date") is not None and new_date > effective["return_date"]:
                raise security.unprocessable("Field 'new_date' cannot be after the return date")
        elif field == "due_date":
            if effective.get("hand_out_date") is not None and new_date < effective["hand_out_date"]:
                raise security.unprocessable("Field 'new_date' cannot be before the hand-out date")
        elif field == "return_date":
            if new_date > today:
                raise security.unprocessable("Field 'new_date' cannot be in the future")
            if effective.get("hand_out_date") is not None and new_date < effective["hand_out_date"]:
                raise security.unprocessable("Field 'new_date' cannot be before the hand-out date")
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
                "old_value": old_text,
                "new_value": new_value,
                "reason": reason,
                "status": "effective",
                "corrected_by": user.user_id,
                "corrected_at": now,
                "created_at": now,
                "version": version,
                "source": "hire_correction",
            },
        )
        docs_updated = _reissue_documents(t, shop_id, hire_id, user)
        return correction_id, old_text, new_value, now, docs_updated

    try:
        correction_id, old_text, new_value, corrected_at, docs_updated = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another correction was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.corrected",
        "hire",
        hire_id,
        {"field": field, "old": old_text, "new": new_value, "reason": reason, "correction_id": correction_id},
    )
    return {
        "correction_id": correction_id,
        "hire_id": hire_id,
        "field": field,
        "old_value": old_text,
        "new_value": new_value,
        "status": "effective",
        "corrected_by": user.user_id,
        "corrected_at": corrected_at,
    }


@router.post("/api/damages/{damage_id}/corrections", status_code=201)
def correct_damage_cost(damage_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "damages.write")
    cost = security.money_field(payload.get("cost_aed"), "cost_aed")
    reason = security.required_text(payload, "reason")

    def write(t):
        damage = db.one(t, "damages", {"shop_id": shop_id, "damage_id": damage_id})
        if damage is None:
            raise HTTPException(status_code=404, detail="damage not found")
        if damage.get("status") == "refused":
            raise HTTPException(status_code=409, detail="a refused damage stays refused and cannot be corrected")
        old_cost = money.dec(damage.get("cost_aed"))
        if cost == old_cost:
            raise security.unprocessable("Field 'cost_aed' is the same as the old value; a correction needs a new cost")
        version = int(damage.get("version") or 1) + 1
        now = clock.now_utc()
        for old in t.read("damage_versions", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
            if old.get("version") == damage.get("version") and old.get("status") in ("pending", "approved", "refused"):
                if old.get("status") != "superseded":
                    t.update("damage_versions", {"status": "superseded"}, {"shop_id": shop_id, "version_row_id": old["version_row_id"]})
        corr_version = t.count("corrections", {"shop_id": shop_id, "damage_id": damage_id}) + 1
        correction_id = db.new_id("cor")
        gate_id = None
        try:
            request = approvals.create_request(
                shop_id,
                "damage_cost",
                f"{damage_id}:v{version}",
                user.user_id,
                {"cost_aed": str(cost), "reason": reason, "correction_id": correction_id},
            )
            gate_id = request.get("id")
        except approvals.ApprovalsRefused:
            gate_id = None
        t.insert(
            "corrections",
            {
                "correction_id": correction_id,
                "shop_id": shop_id,
                "hire_id": damage.get("hire_id"),
                "damage_id": damage_id,
                "booking_id": None,
                "record_type": "damage",
                "record_id": damage_id,
                "field": "damage_cost",
                "old_value": money.fmt(old_cost),
                "new_value": money.fmt(cost),
                "reason": reason,
                "status": "pending_approval",
                "corrected_by": user.user_id,
                "corrected_at": now,
                "created_at": now,
                "version": corr_version,
                "source": "damage_cost_correction",
            },
        )
        t.insert(
            "damage_versions",
            {
                "version_row_id": db.new_id("dvr"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": damage.get("hire_id"),
                "version": version,
                "cost_aed": cost,
                "status": "pending",
                "description": damage.get("description"),
                "note": reason,
                "created_by": user.user_id,
                "created_at": now,
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "refused_by": None,
                "refused_at": None,
                "refuse_reason": None,
                "correction_id": correction_id,
                "gate_request_id": gate_id,
            },
        )
        t.update(
            "damages",
            {
                "cost_aed": cost,
                "version": version,
                "status": "pending",
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "updated_at": now,
            },
            {"shop_id": shop_id, "damage_id": damage_id},
        )
        return correction_id, old_cost, now, version

    try:
        correction_id, old_cost, now, version = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another correction was in the way; the damage now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "damage.cost_corrected",
        "damage",
        damage_id,
        {"old": money.fmt(old_cost), "new": money.fmt(cost), "reason": reason, "correction_id": correction_id, "version": version},
    )
    return {
        "correction_id": correction_id,
        "damage_id": damage_id,
        "status": "pending_approval",
        "cost_aed": money.fmt(cost),
        "version": version,
    }


@router.post("/api/hires/{hire_id}/corrections/damage", status_code=201)
async def add_post_close_damage(hire_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "damages.write")
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    photo = form.get("photo")
    if photo is None or not hasattr(photo, "read"):
        raise security.unprocessable("Field 'photo' is required")
    content = await photo.read()
    if not content:
        raise security.unprocessable("Field 'photo' is required")
    description = security.required_text(data, "description")
    cost = security.money_field(data.get("cost_aed"), "cost_aed")
    reason = security.required_text(data, "reason")
    currency = money.currency()
    damage_id = db.new_id("dmg")
    stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "late-damage"), {"hire_id": hire_id, "damage_id": damage_id})

    def write(t):
        snapshot = db.hire_snapshot(t, shop_id, hire_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="hire not found")
        hire = snapshot["hire"]
        if hire.get("status") not in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="a post-close damage correction needs a closed hire; write it on the open hire")
        now = clock.now_utc()
        correction_id = db.new_id("cor")
        corr_version = t.count("corrections", {"shop_id": shop_id, "hire_id": hire_id}) + 1
        gate_id = None
        try:
            req = approvals.create_request(
                shop_id,
                "damage_cost",
                f"{damage_id}:v1",
                user.user_id,
                {"cost_aed": str(cost), "reason": reason, "correction_id": correction_id},
            )
            gate_id = req.get("id")
        except approvals.ApprovalsRefused:
            gate_id = None
        t.insert(
            "damages",
            {
                "damage_id": damage_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "description": description,
                "status": "pending",
                "cost_aed": cost,
                "version": 1,
                "currency": currency,
                "photo_file_id": stored["file_id"],
                "created_by": user.user_id,
                "created_at": now,
                "updated_at": now,
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "refused_by": None,
                "refused_at": None,
                "refuse_reason": None,
                "post_close": True,
                "closing_correction_id": correction_id,
            },
        )
        t.insert(
            "damage_versions",
            {
                "version_row_id": db.new_id("dvr"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": hire_id,
                "version": 1,
                "cost_aed": cost,
                "status": "pending",
                "description": description,
                "note": reason,
                "created_by": user.user_id,
                "created_at": now,
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "refused_by": None,
                "refused_at": None,
                "refuse_reason": None,
                "correction_id": correction_id,
                "gate_request_id": gate_id,
            },
        )
        t.insert(
            "damage_photos",
            {
                "photo_id": db.new_id("dph"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": hire_id,
                "version": 1,
                "file_id": stored["file_id"],
                "filename": stored["filename"],
                "content_type": stored["content_type"],
                "kind": stored["kind"],
                "is_image": stored["is_image"],
                "size": stored["size"],
                "sha256": stored["sha256"],
                "note": description,
                "evidence_kind": "initial",
                "uploaded_by": user.user_id,
                "uploaded_at": now,
            },
        )
        t.insert(
            "corrections",
            {
                "correction_id": correction_id,
                "shop_id": shop_id,
                "hire_id": hire_id,
                "damage_id": damage_id,
                "booking_id": None,
                "record_type": "damage",
                "record_id": damage_id,
                "field": "damage_cost",
                "old_value": "0.00",
                "new_value": money.fmt(cost),
                "reason": reason,
                "status": "pending_approval",
                "corrected_by": user.user_id,
                "corrected_at": now,
                "created_at": now,
                "version": corr_version,
                "source": "post_close_damage",
            },
        )
        return correction_id, damage_id

    try:
        correction_id, damage_id = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another correction was in the way; the hire now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "hire.post_close_damage_correction",
        "hire",
        hire_id,
        {"damage_id": damage_id, "cost_aed": money.fmt(cost), "reason": reason, "correction_id": correction_id},
    )
    return {"correction_id": correction_id, "damage_id": damage_id, "status": "pending_approval"}


@router.get("/api/hires/{hire_id}/corrections")
def list_corrections(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    if db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id}) is None:
        raise HTTPException(status_code=404, detail="hire not found")
    rows = database.read("corrections", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    corrections = [
        {
            "correction_id": c["correction_id"],
            "hire_id": c["hire_id"],
            "damage_id": c.get("damage_id"),
            "record_type": c.get("record_type"),
            "field": c.get("field"),
            "old_value": c.get("old_value"),
            "new_value": c.get("new_value"),
            "reason": c.get("reason"),
            "status": c.get("status"),
            "corrected_by": c.get("corrected_by"),
            "corrected_at": c.get("corrected_at"),
            "version": c.get("version"),
            "source": c.get("source"),
        }
        for c in rows
    ]
    return {"corrections": corrections, "count": len(corrections)}
