"""Notification routes: list/read notices, durable notify, send-open and escalation scans."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request

from .. import audit, dispatcher, notifications, rbac
from ..auth import get_identity, read_json, read_optional_json
from ..clock import now_utc, parse_iso, today_iso
from ..errors import require_fields, require_fixed, unprocessable
from ..state import run_write
from ..store import store

router = APIRouter()


@router.get("/api/notifications")
async def list_notices(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    return notifications.list_notices_for_user(identity.user_id)


@router.post("/api/notifications/{notice_id}/read")
async def read_notice(notice_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    return notifications.mark_notice_read(identity.user_id, notice_id)


@router.post("/api/notifications/notify")
async def notify(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["recipient_user_id", "kind", "subject", "message"])
    require_fixed(data, "kind", notifications.NOTICE_KINDS)
    rbac.require_admin(identity)
    customer_id = rbac.require_customer(identity)
    result = notifications.notify_held_person(customer_id, data["recipient_user_id"], data["kind"],
                                              data["subject"], data["message"], data.get("idempotency_key"))
    audit.log(identity, "notification.queued", resource_type="notice", resource_id=result["notice_id"],
              category="notification", details={"recipient_user_id": data["recipient_user_id"], "kind": data["kind"]})
    return result


@router.post("/api/notifications/send-open")
async def send_open(request: Request) -> dict[str, Any]:
    get_identity(request)
    return dispatcher.process_notices()


@router.post("/api/escalations/run")
async def run_escalations(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_optional_json(request)
    customer_id = rbac.require_customer(identity)
    key = data.get("idempotency_key")
    st = store()
    if key:
        existing = [r for r in st.read("escalation_runs", {"customer_id": customer_id, "idempotency_key": key}, limit=1)]
        if existing:
            try:
                return json.loads(existing[0]["response_json"])
            except Exception:
                pass
    projects = {p["id"]: p for p in st.read("projects", {"customer_id": customer_id})}
    flagged_ncrs = 0
    notices_created = 0
    existing_events = {(e.get("event_type"), e.get("record_id")) for e in st.read("escalation_events", {"customer_id": customer_id})}
    # 1. non-conformances not raised within 24 hours of the observed failed test/inspection
    for ncr in st.read("nonconformances", {"customer_id": customer_id}):
        ev_key = ("late_ncr", ncr["id"])
        if ev_key in existing_events:
            continue
        try:
            tz = (projects.get(ncr.get("project_id")) or {}).get("timezone")
            obs_day = date.fromisoformat(str(ncr.get("observation_date"))[:10])
            obs_dt = datetime.combine(obs_day, datetime.min.time()).replace(tzinfo=parse_iso(ncr.get("created_at"), "created_at").tzinfo)
            created = parse_iso(ncr.get("created_at"), "created_at")
            late = (created - obs_dt) > timedelta(hours=24)
        except Exception:
            late = False
        if not late:
            continue
        flagged_ncrs += 1
        with st.transaction() as t:
            t.insert("escalation_events", {"id": "esc_" + uuid.uuid4().hex, "customer_id": customer_id,
                                           "event_type": "late_ncr", "record_id": ncr["id"], "created_at": now_utc().isoformat()})
        for role in ("supervising_engineer", "quality_manager"):
            notices_created += notifications.role_holders_notice(
                customer_id, ncr["project_id"], role, "ncr_escalation",
                f"NCR {ncr.get('ncr_number')} raised late",
                f"Non-conformance {ncr.get('ncr_number')} was not raised within 24 hours of the failed test or inspection.")
    # 2. acceptance failures
    for acc in st.read("strength_acceptances", {"customer_id": customer_id}):
        if acc.get("status") != "not accepted":
            continue
        ev_key = ("acceptance_failure", acc["id"])
        if ev_key in existing_events:
            continue
        with st.transaction() as t:
            t.insert("escalation_events", {"id": "esc_" + uuid.uuid4().hex, "customer_id": customer_id,
                                           "event_type": "acceptance_failure", "record_id": acc["id"],
                                           "created_at": now_utc().isoformat()})
        for role in ("quality_manager", "supervising_engineer"):
            notices_created += notifications.role_holders_notice(
                customer_id, acc["project_id"], role, "ncr_escalation", "Strength acceptance failed",
                f"28-day strength acceptance {acc['id']} for pour {acc.get('pour_id')} was not accepted.")
    # 3. major volume deviations
    for rec in st.read("reconciliations", {"customer_id": customer_id}):
        if rec.get("deviation_grade") != "major":
            continue
        ev_key = ("volume_deviation", rec["id"])
        if ev_key in existing_events:
            continue
        with st.transaction() as t:
            t.insert("escalation_events", {"id": "esc_" + uuid.uuid4().hex, "customer_id": customer_id,
                                           "event_type": "volume_deviation", "record_id": rec["id"],
                                           "created_at": now_utc().isoformat()})
        for role in ("supervising_engineer", "quality_manager"):
            notices_created += notifications.role_holders_notice(
                customer_id, rec["project_id"], role, "ncr_escalation", "Major volume deviation",
                f"Pour {rec.get('pour_id')} has a major volume deviation of {rec.get('difference_percent')}%.")
    result = {"flagged_ncrs": flagged_ncrs, "notices_created": notices_created, "checked_at": now_utc().isoformat()}
    try:
        with st.transaction() as t:
            t.insert("escalation_runs", {"id": "escrun_" + uuid.uuid4().hex, "customer_id": customer_id,
                                         "idempotency_key": key, "response_json": json.dumps(result),
                                         "created_at": now_utc().isoformat()})
    except Exception:
        pass
    audit.log(identity, "escalations.run", resource_type="escalation", category="notification",
              details={"flagged_ncrs": flagged_ncrs, "notices_created": notices_created})
    return result
