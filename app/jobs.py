"""Job routes: list, create, read, edit, remove, close, admin correct, start and mark-done.

A job is created open by its customer party after fail-closed validation
(trade, description, Dubai location, preferred date not before local_today and
an AED budget).  It is visible only to its owner, eligible contractors and
admin; a closed or cancelled job refuses changes.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from . import audit as audit_mod, config, db, lifecycle, money, rbac, security
from .adapters import payment_escrow_adapter as escrow_adapter
from .adapters import task_listing_adapter as listing_adapter
from .adapters import transaction_state_machine_adapter as tsm_adapter
from .models import (
    CORRECTABLE_JOB_FIELDS,
    request_parameters,
    JOB_STATUSES,
    TRADE_CATEGORIES,
    conflict,
    forbidden,
    job_reply,
    not_found,
    read_json_object,
    require_fields,
    require_fixed,
    require_text,
    unprocessable,
)

router = APIRouter()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def fetch_job(conn, job_id: str):
    return conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()


def require_job(conn, job_id: str):
    job = fetch_job(conn, job_id)
    if not job:
        raise not_found("job")
    return job


def job_totals(conn, job) -> dict | None:
    return escrow_adapter.job_totals(conn, job)


def job_reply_for(conn, job) -> dict:
    names = {
        "customer_name": rbac.profile_name(conn, job["customer_profile_id"]),
        "contractor_name": rbac.profile_name(conn, job["awarded_contractor_profile_id"]) or None,
    }
    return job_reply(job, job_totals(conn, job), names)


def _job_snapshot(conn, job) -> dict:
    return job_reply_for(conn, job)


def _job_row_for_update(conn, job_id: str):
    return conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()


@router.get("/v1/jobs")
async def list_jobs(request: Request):
    user = security.current_user(request)
    params = await request_parameters(request)
    status_filter = require_fixed(params.get("status"), "status", JOB_STATUSES, required=False)
    trade_filter = require_fixed(params.get("trade_category"), "trade_category",
                                 TRADE_CATEGORIES, required=False)
    keyword = params.get("keyword")
    max_budget = None
    if params.get("max_budget") not in (None, ""):
        try:
            max_budget = money.parse_money(params.get("max_budget"), "max_budget", positive=True)
        except money.MoneyError as exc:
            raise unprocessable(exc.field, exc.reason)
    with db.transaction() as conn:
        rows = rbac.visible_jobs(conn, user)
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "job", "*", "list")
        rows = listing_adapter.filter_jobs(
            rows, status=status_filter, trade_category=trade_filter,
            max_budget=max_budget, keyword=keyword,
        )
        return [job_reply_for(conn, row) for row in rows]


@router.post("/v1/jobs")
async def create_job(request: Request):
    user = security.current_user(request)
    customer_profile = security.require_party(user, "customer")
    data = await read_json_object(request)
    normalized = listing_adapter.validate_job(data)
    with db.transaction() as conn:
        job_id = _new_id("job")
        now = config.now_iso()
        conn.execute(
            "INSERT INTO jobs(job_id, customer_profile_id, trade_category, description, location_text, "
            "latitude, longitude, preferred_date, budget_aed, currency, tax_inclusive, status, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)",
            (job_id, customer_profile, normalized["trade_category"], normalized["description"],
             normalized["location_text"], normalized["latitude"], normalized["longitude"],
             normalized["preferred_date"], normalized["budget_aed"], normalized["currency"],
             1 if normalized["tax_inclusive"] else 0, now, now),
        )
        job = fetch_job(conn, job_id)
        reply = job_reply_for(conn, job)
        audit_mod.append(conn, user, "job.created", "job", job_id, before=None, after=reply)
    return reply


@router.get("/v1/jobs/{job_id}")
def read_job(job_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        rbac.audit_admin_override(conn, user, "job", job_id, "read")
        return job_reply_for(conn, job)


@router.patch("/v1/jobs/{job_id}")
async def edit_job(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["description"])
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        customer_profile = security.party_id(user, "customer")
        if not customer_profile or job["customer_profile_id"] != customer_profile:
            raise forbidden("only the job's customer may edit this job")
        if job["status"] != "open":
            raise conflict(f"job is not open (status {job['status']}); it can no longer be edited")
        allowed_keys = {"description", "location_text", "latitude", "longitude", "preferred_date",
                        "budget_aed", "currency", "trade_category", "tax_inclusive"}
        patch = {k: v for k, v in data.items() if k in allowed_keys}
        normalized = listing_adapter.validate_job(patch, existing=dict(job))
        before = job_reply_for(conn, job)
        now = config.now_iso()
        conn.execute(
            "UPDATE jobs SET trade_category=?, description=?, location_text=?, latitude=?, longitude=?, "
            "preferred_date=?, budget_aed=?, currency=?, tax_inclusive=?, updated_at=? WHERE job_id=?",
            (normalized["trade_category"], normalized["description"], normalized["location_text"],
             normalized["latitude"], normalized["longitude"], normalized["preferred_date"],
             normalized["budget_aed"], normalized["currency"],
             1 if normalized["tax_inclusive"] else 0, now, job_id),
        )
        updated = fetch_job(conn, job_id)
        after = job_reply_for(conn, updated)
        audit_mod.append(conn, user, "job.updated", "job", job_id, before=before, after=after)
    return after


@router.delete("/v1/jobs/{job_id}")
def remove_job(job_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        customer_profile = security.party_id(user, "customer")
        if not customer_profile or job["customer_profile_id"] != customer_profile:
            raise forbidden("only the job's customer may remove this job")
        if job["status"] != "open":
            raise conflict(f"job is {job['status']}; only an open job can be removed")
        bid_count = conn.execute("SELECT COUNT(*) AS n FROM bids WHERE job_id=?", (job_id,)).fetchone()["n"]
        hold = escrow_adapter.get_hold(conn, job_id)
        if bid_count or hold:
            raise conflict("job has a bid or a payment hold attached; it cannot be removed")
        try:
            lifecycle.assert_transition(job["status"], "cancelled", "customer")
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc))
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='cancelled', cancel_reason=?, updated_at=? WHERE job_id=?",
                     ("removed by customer", now, job_id))
        updated = fetch_job(conn, job_id)
        before = {"status": job["status"]}
        after = {"status": "cancelled", "reason": "removed by customer"}
        audit_mod.append(conn, user, "job.cancelled", "job", job_id, before=before, after=after)
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "cancelled",
                                     {"reason": "removed by customer"})
    return {"job_id": job_id, "status": updated["status"]}


@router.post("/v1/jobs/{job_id}/close")
async def close_job(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["reason"])
    reason = require_text(data, "reason", max_len=500)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        customer_profile = security.party_id(user, "customer")
        is_owner = bool(customer_profile and job["customer_profile_id"] == customer_profile)
        if not (rbac.is_admin(user) or is_owner):
            raise forbidden("only the job's customer or a platform admin may close this job")
        actor_role = "admin" if rbac.is_admin(user) and not is_owner else "customer"
        try:
            lifecycle.assert_transition(job["status"], "closed", actor_role)
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc))
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='closed', closed_at=?, updated_at=? WHERE job_id=?",
                     (now, now, job_id))
        audit_mod.append(conn, user, "job.closed", "job", job_id,
                         before={"status": job["status"]},
                         after={"status": "closed", "reason": reason, "closed_at": now})
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "closed", {"reason": reason})
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "job", job_id, "close")
    return {"job_id": job_id, "status": "closed", "closed_at": now}


@router.post("/v1/jobs/{job_id}/correct")
async def correct_job(job_id: str, request: Request):
    user = security.current_user(request)
    security.require_role(user, "admin")
    data = await read_json_object(request)
    require_fields(data, ["field", "new_value", "reason"])
    field = require_fixed(data.get("field"), "field", CORRECTABLE_JOB_FIELDS)
    reason = require_text(data, "reason", max_len=500)
    new_value = data.get("new_value")
    if field in ("description", "location_text"):
        if not isinstance(new_value, str) or not new_value.strip():
            raise unprocessable("new_value", f"must be a non-empty string for {field}")
        new_value = new_value.strip()
        if field == "description":
            clean_value = new_value[:4000]
        else:
            clean_value = new_value[:500]
    elif field == "preferred_date":
        from .models import require_date
        clean_value = require_date(new_value, "new_value", not_before=config.local_today())
    else:  # trade_category
        clean_value = require_fixed(new_value, "new_value", TRADE_CATEGORIES)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job:
            raise not_found("job")
        old_value = job[field]
        if isinstance(old_value, str) and field == "description" and len(old_value) > 4000:
            old_value = old_value[:4000]
        if clean_value == old_value:
            raise unprocessable("new_value",
                                "must differ from the current value; making the record again with the same value is not a correction")
        conn.execute(f"UPDATE jobs SET {field}=?, updated_at=? WHERE job_id=?",
                     (clean_value, config.now_iso(), job_id))
        updated = fetch_job(conn, job_id)
        after_reply = job_reply_for(conn, updated)
        audit_mod.append(conn, user, "job.corrected", "job", job_id,
                         before={field: old_value, "reason": reason},
                         after={field: clean_value, "reason": reason})
    return after_reply


@router.post("/v1/jobs/{job_id}/start")
def start_job(job_id: str, request: Request):
    user = security.current_user(request)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        contractor_profile = security.party_id(user, "contractor")
        is_admin = rbac.is_admin(user)
        is_awarded = bool(contractor_profile
                          and job["awarded_contractor_profile_id"] == contractor_profile)
        if not (is_admin or is_awarded):
            raise forbidden("only the awarded contractor (or a platform admin) may start this job")
        actor_role = "admin" if is_admin and not is_awarded else "contractor"
        try:
            lifecycle.assert_transition(job["status"], "in_progress", actor_role)
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc))
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='in_progress', started_at=?, updated_at=? WHERE job_id=?",
                     (now, now, job_id))
        audit_mod.append(conn, user, "job.started", "job", job_id,
                         before={"status": job["status"]},
                         after={"status": "in_progress", "started_at": now})
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "in_progress",
                                     {"started_at": now})
    return {"job_id": job_id, "status": "in_progress",
            "contractor_profile_id": job["awarded_contractor_profile_id"], "started_at": now}


@router.post("/v1/jobs/{job_id}/mark-done")
async def mark_done(job_id: str, request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["completion_note"])
    note = require_text(data, "completion_note", max_len=1000)
    with db.transaction() as conn:
        job = fetch_job(conn, job_id)
        if not job or not rbac.can_view_job(conn, user, job):
            raise not_found("job")
        customer_profile = security.party_id(user, "customer")
        if not customer_profile or job["customer_profile_id"] != customer_profile:
            raise forbidden("only the job's customer may mark the job done")
        try:
            lifecycle.assert_transition(job["status"], "marked_done", "customer")
        except lifecycle.LifecycleError as exc:
            raise conflict(str(exc) + "; the job must be awarded and started first")
        now = config.now_iso()
        conn.execute("UPDATE jobs SET status='marked_done', marked_done_at=?, completion_note=?, "
                     "updated_at=? WHERE job_id=?", (now, note, now, job_id))
        audit_mod.append(conn, user, "job.marked_done", "job", job_id,
                         before={"status": job["status"]},
                         after={"status": "marked_done", "completion_note": note, "marked_done_at": now})
        tsm_adapter.audit_transition(conn, user, job_id, job["status"], "marked_done",
                                     {"completion_note": note})
    return {"job_id": job_id, "status": "marked_done", "marked_done_at": now}
