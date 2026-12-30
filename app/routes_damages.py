"""Workshop staff or manager writes damage with description, currency cost and
photo; lists versions; adds evidence; changes cost only before close; manager
approves or refuses.  A changed cost or new evidence supersedes the earlier
approval and needs a new one, refusal charges nothing, and double approval
charges once.
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app import approvals, audit_log, clock, db, documents, files_store, money, security
from app.security import CurrentUser, get_current_user

router = APIRouter()


def _currency() -> str:
    try:
        return money.currency()
    except money.MoneySettingError as exc:
        raise HTTPException(status_code=503, detail=f"Money setting '{exc.setting}' is not set")


def _damage_or_404(database, shop_id: str, damage_id: str) -> dict:
    row = db.one(database, "damages", {"shop_id": shop_id, "damage_id": damage_id})
    if row is None:
        raise HTTPException(status_code=404, detail="damage not found")
    return row


def _active_managers(database, shop_id: str) -> list[dict]:
    return database.read("staff", {"shop_id": shop_id, "role": "manager", "status": "active"}, order="id")


def other_manager_exists(database, shop_id: str, user_id: str) -> bool:
    return any(m["user_id"] != user_id for m in _active_managers(database, shop_id))


def _version_row(database, shop_id: str, damage_id: str, version: int) -> dict | None:
    for row in database.read("damage_versions", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
        if row.get("version") == version:
            return row
    return None


def _new_gate_request(shop_id: str, damage_id: str, version: int, requester_id: str, details: dict) -> str | None:
    try:
        request = approvals.create_request(shop_id, "damage_cost", f"{damage_id}:v{version}", requester_id, details)
        return request.get("id")
    except approvals.ApprovalsRefused:
        return None


def _damage_out(database, shop_id: str, damage: dict, with_history: bool = False) -> dict:
    out = {
        "damage_id": damage["damage_id"],
        "hire_id": damage["hire_id"],
        "status": damage.get("status"),
        "cost_aed": money.fmt(damage.get("cost_aed")),
        "currency": damage.get("currency") or _currency(),
        "description": damage.get("description"),
        "version": damage.get("version"),
        "approved_by": damage.get("approved_by"),
        "approved_at": damage.get("approved_at"),
        "self_approved": damage.get("self_approved"),
        "refused_by": damage.get("refused_by"),
        "refused_at": damage.get("refused_at"),
        "refuse_reason": damage.get("refuse_reason"),
        "created_by": damage.get("created_by"),
        "created_at": damage.get("created_at"),
        "post_close": bool(damage.get("post_close")),
    }
    if with_history:
        versions = database.read("damage_versions", {"shop_id": shop_id, "damage_id": damage["damage_id"]}, order="id")
        out["versions"] = [
            {
                "version": v.get("version"),
                "cost_aed": money.fmt(v.get("cost_aed")),
                "status": v.get("status"),
                "created_by": v.get("created_by"),
                "created_at": v.get("created_at"),
                "approved_by": v.get("approved_by"),
                "approved_at": v.get("approved_at"),
                "self_approved": v.get("self_approved"),
                "refused_by": v.get("refused_by"),
                "refused_at": v.get("refused_at"),
                "refuse_reason": v.get("refuse_reason"),
                "correction_id": v.get("correction_id"),
                "note": v.get("note"),
            }
            for v in versions
        ]
        photos = database.read("damage_photos", {"shop_id": shop_id, "damage_id": damage["damage_id"]}, order="id")
        out["photos"] = [
            {
                "file_id": p["file_id"],
                "filename": p.get("filename"),
                "kind": p.get("kind"),
                "is_image": bool(p.get("is_image")),
                "note": p.get("note"),
                "uploaded_by": p.get("uploaded_by"),
                "uploaded_at": p.get("uploaded_at"),
            }
            for p in photos
        ]
    return out


async def _multipart(request: Request):
    form = await request.form()
    data = {k: v for k, v in form.items() if not hasattr(v, "read")}
    uploads = {k: v for k, v in form.items() if hasattr(v, "read")}
    return data, uploads


@router.post("/api/hires/{hire_id}/damages", status_code=201)
async def write_damage(hire_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "damages.write")
    data, uploads = await _multipart(request)
    description = security.required_text(data, "description")
    cost = security.money_field(data.get("cost_aed"), "cost_aed")
    currency = _currency()
    photo = uploads.get("photo")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    content = await photo.read()
    if not content:
        raise security.unprocessable("Field 'photo' is required")
    damage_id = db.new_id("dmg")
    stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "damage-photo"), {"damage_id": damage_id})

    database = db.get_db()
    hire = db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if hire is None:
        raise HTTPException(status_code=404, detail="hire not found")
    if hire.get("status") in ("closed", "closed_lost"):
        raise HTTPException(status_code=409, detail="this hire is closed; add a post-close damage through the corrections route")
    if hire.get("status") == "out":
        raise HTTPException(status_code=409, detail="the tool has not been returned yet; record the return before writing damage")
    if hire.get("status") not in ("awaiting_check", "returned", "settled"):
        raise HTTPException(status_code=409, detail=f"damage cannot be written on a hire that is {hire.get('status')}")
    now = clock.now_utc()
    gate_id = _new_gate_request(shop_id, damage_id, 1, user.user_id, {"description": description, "cost_aed": str(cost)})

    def write(t):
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
                "post_close": False,
                "closing_correction_id": None,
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
                "note": None,
                "created_by": user.user_id,
                "created_at": now,
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "refused_by": None,
                "refused_at": None,
                "refuse_reason": None,
                "correction_id": None,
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
        return damage_id

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another damage change was in the way; try again")
    audit_log.record(
        shop_id,
        user.user_id,
        "damage.written",
        "damage",
        damage_id,
        {"hire_id": hire_id, "description": description, "cost_aed": money.fmt(cost)},
    )
    return {"damage_id": damage_id, "hire_id": hire_id, "status": "pending", "cost_aed": money.fmt(cost), "currency": currency}


@router.get("/api/hires/{hire_id}/damages")
def list_damages(hire_id: str, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "hires.read")
    database = db.get_db()
    if db.one(database, "hires", {"shop_id": shop_id, "hire_id": hire_id}) is None:
        raise HTTPException(status_code=404, detail="hire not found")
    rows = database.read("damages", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    damages = [_damage_out(database, shop_id, d, with_history=True) for d in rows]
    return {"damages": damages, "count": len(damages)}


@router.post("/api/damages/{damage_id}/evidence")
async def add_evidence(damage_id: str, request: Request, user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "damages.write")
    data, uploads = await _multipart(request)
    photo = uploads.get("photo")
    if photo is None:
        raise security.unprocessable("Field 'photo' is required")
    content = await photo.read()
    if not content:
        raise security.unprocessable("Field 'photo' is required")
    note = security.optional_text(data, "note")
    stored = files_store.store_bytes(shop_id, content, getattr(photo, "filename", "damage-evidence"), {"damage_id": damage_id})

    def write(t):
        damage = db.one(t, "damages", {"shop_id": shop_id, "damage_id": damage_id})
        if damage is None:
            raise HTTPException(status_code=404, detail="damage not found")
        hire = db.one(t, "hires", {"shop_id": shop_id, "hire_id": damage["hire_id"]}) or {}
        if hire.get("status") in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="this hire is closed; add a post-close damage through the corrections route")
        if damage.get("status") == "refused":
            raise HTTPException(status_code=409, detail="a refused damage cannot be changed")
        version = int(damage.get("version") or 1) + 1
        now = clock.now_utc()
        # The earlier approval no longer holds once new evidence is added.
        for old in t.read("damage_versions", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
            if old.get("status") in ("pending", "approved") and old.get("version") == damage.get("version"):
                t.update("damage_versions", {"status": "superseded"}, {"shop_id": shop_id, "version_row_id": old["version_row_id"]})
        gate_id = _new_gate_request(shop_id, damage_id, version, user.user_id, {"note": note, "cost_aed": money.fmt(damage.get("cost_aed"))})
        t.insert(
            "damage_versions",
            {
                "version_row_id": db.new_id("dvr"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": damage["hire_id"],
                "version": version,
                "cost_aed": damage.get("cost_aed"),
                "status": "pending",
                "description": damage.get("description"),
                "note": note,
                "created_by": user.user_id,
                "created_at": now,
                "approved_by": None,
                "approved_at": None,
                "self_approved": None,
                "refused_by": None,
                "refused_at": None,
                "refuse_reason": None,
                "correction_id": None,
                "gate_request_id": gate_id,
            },
        )
        t.update(
            "damages",
            {"status": "pending", "version": version, "approved_by": None, "approved_at": None, "self_approved": None, "updated_at": now},
            {"shop_id": shop_id, "damage_id": damage_id},
        )
        t.insert(
            "damage_photos",
            {
                "photo_id": db.new_id("dph"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": damage["hire_id"],
                "version": version,
                "file_id": stored["file_id"],
                "filename": stored["filename"],
                "content_type": stored["content_type"],
                "kind": stored["kind"],
                "is_image": stored["is_image"],
                "size": stored["size"],
                "sha256": stored["sha256"],
                "note": note,
                "evidence_kind": "evidence",
                "uploaded_by": user.user_id,
                "uploaded_at": now,
            },
        )
        return version

    try:
        version = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another damage change was in the way; the damage now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "damage.evidence_added",
        "damage",
        damage_id,
        {"version": version, "note": note, "file_id": stored["file_id"]},
    )
    return {"damage_id": damage_id, "status": "pending", "file_id": stored["file_id"], "version": version}


@router.patch("/api/damages/{damage_id}/cost")
def change_damage_cost(damage_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "damages.write")
    cost = security.money_field(payload.get("cost_aed"), "cost_aed")
    reason = security.required_text(payload, "reason")

    def write(t):
        damage = db.one(t, "damages", {"shop_id": shop_id, "damage_id": damage_id})
        if damage is None:
            raise HTTPException(status_code=404, detail="damage not found")
        hire = db.one(t, "hires", {"shop_id": shop_id, "hire_id": damage["hire_id"]}) or {}
        if hire.get("status") in ("closed", "closed_lost"):
            raise HTTPException(status_code=409, detail="this hire is closed; the damage cost is corrected through the corrections route")
        if damage.get("status") == "refused":
            raise HTTPException(status_code=409, detail="a refused damage cannot be changed")
        if cost == money.dec(damage.get("cost_aed")):
            raise security.unprocessable("Field 'cost_aed' is the same as the current cost; a change needs a different cost")
        old_cost = money.dec(damage.get("cost_aed"))
        version = int(damage.get("version") or 1) + 1
        now = clock.now_utc()
        for old in t.read("damage_versions", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
            if old.get("version") == damage.get("version") and old.get("status") in ("pending", "approved"):
                t.update("damage_versions", {"status": "superseded"}, {"shop_id": shop_id, "version_row_id": old["version_row_id"]})
        gate_id = _new_gate_request(shop_id, damage_id, version, user.user_id, {"cost_aed": str(cost), "reason": reason})
        t.insert(
            "damage_versions",
            {
                "version_row_id": db.new_id("dvr"),
                "shop_id": shop_id,
                "damage_id": damage_id,
                "hire_id": damage["hire_id"],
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
                "correction_id": None,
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
        return version, old_cost

    try:
        version, old_cost = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another damage change was in the way; the damage now stands as shown")
    audit_log.record(
        shop_id,
        user.user_id,
        "damage.cost_changed",
        "damage",
        damage_id,
        {"old_cost": money.fmt(old_cost), "new_cost": money.fmt(cost), "reason": reason, "version": version},
    )
    return {"damage_id": damage_id, "status": "pending", "cost_aed": money.fmt(cost), "version": version}


@router.post("/api/damages/{damage_id}/approve")
def approve_damage(damage_id: str, payload: dict = Body(default={}), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    note = security.optional_text(payload or {}, "note")
    currency = _currency()

    def write(t):
        damage = db.one(t, "damages", {"shop_id": shop_id, "damage_id": damage_id})
        if damage is None:
            raise HTTPException(status_code=404, detail="damage not found")
        status = damage.get("status")
        if status == "approved":
            raise HTTPException(status_code=409, detail="this damage cost was already approved; a second press charges once")
        if status == "refused":
            raise HTTPException(status_code=409, detail="a refused damage cannot be approved")
        if status != "pending":
            raise HTTPException(status_code=409, detail=f"this damage is {status} and cannot be approved")
        version = int(damage.get("version") or 1)
        version_row = _version_row(t, shop_id, damage_id, version) or {}
        requester = version_row.get("created_by") or damage.get("created_by")
        own = requester == user.user_id
        if own and other_manager_exists(t, shop_id, user.user_id):
            raise HTTPException(
                status_code=403,
                detail="you wrote this damage charge; another active manager must approve it",
            )
        self_approved = own
        gate_request_id = version_row.get("gate_request_id")
        if not self_approved:
            target = f"{damage_id}:v{version}"
            try:
                approvals.approve(shop_id, "damage_cost", target, user.user_id, gate_request_id)
            except approvals.ApprovalsRefused as exc:
                raise HTTPException(status_code=409, detail=exc.reason)
        now = clock.now_utc()
        t.update(
            "damage_versions",
            {"status": "approved", "approved_by": user.user_id, "approved_at": now, "self_approved": self_approved},
            {"shop_id": shop_id, "version_row_id": version_row.get("version_row_id")},
        )
        t.update(
            "damages",
            {
                "status": "approved",
                "approved_by": user.user_id,
                "approved_at": now,
                "self_approved": self_approved,
                "updated_at": now,
            },
            {"shop_id": shop_id, "damage_id": damage_id},
        )
        # A damage-cost correction (including one added after close) becomes effective now.
        for correction in t.read("corrections", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
            if correction.get("status") == "pending_approval":
                t.update(
                    "corrections",
                    {"status": "effective", "corrected_at": now},
                    {"shop_id": shop_id, "correction_id": correction["correction_id"]},
                )
        # On a closed hire the receipt is reissued from the corrected record; only its latest version counts.
        hire = db.one(t, "hires", {"shop_id": shop_id, "hire_id": damage["hire_id"]}) or {}
        if hire.get("status") in ("closed", "closed_lost"):
            doc = documents.issue_receipt(t, shop_id, damage["hire_id"], user.user_id, user.name)
            t.update("hires", {"receipt_document_id": doc["document_id"], "updated_at": now}, {"shop_id": shop_id, "hire_id": damage["hire_id"]})
        return damage, self_approved, version

    try:
        damage, self_approved, version = db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another decision was in the way; the damage now stands as shown")
    charged = money.fmt(damage.get("cost_aed"))
    audit_log.record(
        shop_id,
        user.user_id,
        "damage.approved",
        "damage",
        damage_id,
        {"version": version, "cost_aed": charged, "self_approved": self_approved, "note": note},
    )
    database = db.get_db()
    updated = _damage_or_404(database, shop_id, damage_id)
    return {
        "damage_id": damage_id,
        "status": "approved",
        "approved_by": user.user_id,
        "approved_at": updated.get("approved_at"),
        "self_approved": self_approved,
        "charged_amount": charged,
        "currency": currency,
    }


@router.post("/api/damages/{damage_id}/refuse")
def refuse_damage(damage_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user)):
    shop_id = security.require_permission(user, "approvals.decide")
    reason = security.required_text(payload, "reason")

    def write(t):
        damage = db.one(t, "damages", {"shop_id": shop_id, "damage_id": damage_id})
        if damage is None:
            raise HTTPException(status_code=404, detail="damage not found")
        if damage.get("status") != "pending":
            raise HTTPException(status_code=409, detail=f"this damage is {damage.get('status')} and cannot be refused")
        version = int(damage.get("version") or 1)
        version_row = _version_row(t, shop_id, damage_id, version) or {}
        requester = version_row.get("created_by") or damage.get("created_by")
        own = requester == user.user_id
        if own and other_manager_exists(t, shop_id, user.user_id):
            raise HTTPException(status_code=403, detail="you wrote this damage charge; another active manager must decide it")
        if not own:
            try:
                approvals.reject(shop_id, "damage_cost", f"{damage_id}:v{version}", user.user_id, reason, version_row.get("gate_request_id"))
            except approvals.ApprovalsRefused:
                pass
        now = clock.now_utc()
        t.update(
            "damage_versions",
            {"status": "refused", "refused_by": user.user_id, "refused_at": now, "refuse_reason": reason},
            {"shop_id": shop_id, "version_row_id": version_row.get("version_row_id")},
        )
        t.update(
            "damages",
            {"status": "refused", "refused_by": user.user_id, "refused_at": now, "refuse_reason": reason, "updated_at": now},
            {"shop_id": shop_id, "damage_id": damage_id},
        )
        for correction in t.read("corrections", {"shop_id": shop_id, "damage_id": damage_id}, order="id"):
            if correction.get("status") == "pending_approval":
                t.update("corrections", {"status": "not_effective"}, {"shop_id": shop_id, "correction_id": correction["correction_id"]})
        return reason

    try:
        db.transaction(write)
    except db.Conflict:
        raise HTTPException(status_code=409, detail="another decision was in the way; the damage now stands as shown")
    audit_log.record(shop_id, user.user_id, "damage.refused", "damage", damage_id, {"reason": reason})
    return {"damage_id": damage_id, "status": "refused", "reason": reason}
