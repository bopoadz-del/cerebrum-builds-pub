"""Daily pour diary routes: fixed headings, named delay reporters, open confirmations, close and corrections."""
from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Request

from .. import audit, rbac
from ..auth import get_identity, read_json
from ..clock import now_utc, today_iso
from ..errors import conflict, not_found, require_fields, unprocessable
from ..files import evidence_list
from ..state import run_write
from ..store import store

router = APIRouter()

HEADINGS = ["weather", "labour_and_plant", "activities", "deliveries", "instructions", "visitors", "delays", "incidents"]
DIARY_CORRECTABLE = ["weather", "labour_and_plant", "activities", "deliveries", "instructions", "visitors",
                     "delays", "incidents", "site_name", "diary_date", "things_to_confirm"]


def _tz(project_id: Optional[str]) -> str:
    p = store().get("projects", project_id) if project_id else None
    return (p or {}).get("timezone") or ""


def _unknown(value: Any) -> str:
    if value is None:
        return "UNKNOWN"
    if isinstance(value, str):
        return value if value.strip() else "UNKNOWN"
    return str(value)


def _delays(value: Any) -> list[dict[str, str]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise unprocessable("delays must be a list of {description, reported_by}", "delays")
    out = []
    for i, d in enumerate(value):
        if not isinstance(d, dict):
            raise unprocessable(f"delays[{i}] must be an object with description and reported_by", "delays")
        desc = d.get("description")
        by = d.get("reported_by")
        if not isinstance(desc, str) or not desc.strip():
            raise unprocessable(f"delays[{i}].description is required", "delays")
        if not isinstance(by, str) or not by.strip():
            raise unprocessable(f"delays[{i}].reported_by is required: every delay names who reported it", "delays")
        out.append({"description": desc.strip(), "reported_by": by.strip()})
    return out


def _confirm_items(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise unprocessable("things_to_confirm must be a list of text items", "things_to_confirm")
    return [x.strip() for x in value]


def _open_items(customer_id: str, diary: dict[str, Any], t: Any = None) -> list[str]:
    items = json.loads(diary.get("things_to_confirm_json") or "[]")
    reader = t if t is not None else store()
    confs = reader.read("diary_confirmations", {"customer_id": customer_id, "diary_id": diary["id"]})
    answered = {c.get("item") for c in confs}
    return [i for i in items if i not in answered]


def _confirmations_view(customer_id: str, diary: dict[str, Any]) -> list[dict[str, Any]]:
    items = json.loads(diary.get("things_to_confirm_json") or "[]")
    confs = store().read("diary_confirmations", {"customer_id": customer_id, "diary_id": diary["id"]}, order="created_at")
    by_item = {c.get("item"): c for c in confs}
    out = []
    for item in items:
        c = by_item.get(item)
        out.append({"item": item, "answer": c.get("answer") if c else None,
                    "answered_on": c.get("answered_on") if c else None,
                    "answered_by": c.get("answered_by") if c else None, "open": c is None})
    return out


@router.post("/api/diaries")
async def create_diary(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["project_id", "site_name", "diary_date", "weather", "labour_and_plant", "activities"])
    project = rbac.require_project_access(identity, data["project_id"])
    tz = project.get("timezone") or _tz(data["project_id"])
    try:
        diary_day = date.fromisoformat(str(data["diary_date"])[:10])
    except Exception:
        raise unprocessable("diary_date must be an ISO date", "diary_date")
    if diary_day > date.fromisoformat(today_iso(tz)):
        raise unprocessable("diary_date must not be in the future", "diary_date")
    delays = _delays(data.get("delays"))
    things = _confirm_items(data.get("things_to_confirm"))
    site = data["site_name"].strip()
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        same = [d for d in t.read("diaries", {"customer_id": customer_id, "project_id": data["project_id"],
                                               "site_name": site, "diary_date": diary_day.isoformat()})]
        if same:
            raise conflict(f"a diary already exists for site_name {site} on diary_date {diary_day.isoformat()}: one diary for one day on one site")
        did = "diary_" + uuid.uuid4().hex
        now = now_utc().isoformat()
        t.insert("diaries", {
            "id": did, "customer_id": customer_id, "project_id": data["project_id"], "site_name": site,
            "diary_date": diary_day.isoformat(), "weather": _unknown(data.get("weather")),
            "labour_and_plant": _unknown(data.get("labour_and_plant")), "activities": _unknown(data.get("activities")),
            "deliveries": _unknown(data.get("deliveries")), "instructions": _unknown(data.get("instructions")),
            "visitors": _unknown(data.get("visitors")), "delays_json": json.dumps(delays),
            "incidents": _unknown(data.get("incidents")), "things_to_confirm_json": json.dumps(things),
            "status": "open", "closed_at": None, "closed_by": None, "close_note": None,
            "created_by": identity.user_id, "created_at": now, "updated_at": now,
        })
        return {"diary_id": did, "status": "open", "diary_date": diary_day.isoformat(), "headings": HEADINGS,
                "delays": delays, "open_confirmations": things}
    result = run_write(customer_id, f"diary.create:{data['project_id']}", data.get("idempotency_key"), _do)
    audit.log(identity, "diary.created", resource_type="diary", resource_id=result["diary_id"],
              project_id=data["project_id"], category="diary", details={"site_name": site, "diary_date": result["diary_date"]})
    return result


@router.get("/api/diaries")
async def list_diaries(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    if not identity.customer_id:
        return {"diaries": [], "count": 0}
    rows = store().read("diaries", {"customer_id": identity.customer_id}, order="diary_date")
    diaries = [{
        "diary_id": r["id"], "project_id": r.get("project_id"), "site_name": r.get("site_name"),
        "diary_date": r.get("diary_date"), "status": r.get("status"), "created_at": r.get("created_at"),
    } for r in rows]
    return {"diaries": diaries, "count": len(diaries)}


@router.get("/api/diaries/{diary_id}")
async def read_diary(diary_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    diary = store().require_one("diaries", diary_id, identity.customer_id, "diary")
    rbac.require_project_access(identity, diary["project_id"])
    corrs = store().read("diary_corrections", {"customer_id": identity.customer_id, "diary_id": diary_id}, order="created_at")
    corrections = [{
        "correction_id": c["id"], "field_name": c.get("field_name"), "previous_value": c.get("previous_value"),
        "new_value": c.get("new_value"), "reason": c.get("reason"), "corrected_by": c.get("corrected_by"),
        "created_at": c.get("created_at"),
    } for c in corrs]
    from .pours import _exceedance_view
    pours = store().read("pours", {"customer_id": identity.customer_id, "project_id": diary["project_id"]})
    pour_ids = {p["id"] for p in pours}
    excs = [e for e in store().read("temperature_exceedances", {"customer_id": identity.customer_id, "project_id": diary["project_id"]}, order="created_at")
            if e.get("pour_id") in pour_ids]
    return {
        "diary_id": diary["id"], "project_id": diary.get("project_id"), "site_name": diary.get("site_name"),
        "diary_date": diary.get("diary_date"), "status": diary.get("status"), "weather": diary.get("weather"),
        "labour_and_plant": diary.get("labour_and_plant"), "activities": diary.get("activities"),
        "deliveries": diary.get("deliveries"), "instructions": diary.get("instructions"),
        "visitors": diary.get("visitors"), "delays": json.loads(diary.get("delays_json") or "[]"),
        "incidents": diary.get("incidents"), "confirmations": _confirmations_view(identity.customer_id, diary),
        "corrections": corrections,
        "evidence": evidence_list(identity.customer_id, "diary", diary_id, _tz(diary.get("project_id"))),
        "over_temperature_holds": [_exceedance_view(e) for e in excs],
    }


@router.post("/api/diaries/{diary_id}/confirmations")
async def answer_confirmation(diary_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["item", "answer", "answered_on"])
    diary = store().require_one("diaries", diary_id, identity.customer_id, "diary")
    rbac.require_project_access(identity, diary["project_id"])
    item = str(data["item"]).strip()
    try:
        answered_day = date.fromisoformat(str(data["answered_on"])[:10])
    except Exception:
        raise unprocessable("answered_on must be an ISO date", "answered_on")
    if answered_day > date.fromisoformat(today_iso(_tz(diary.get("project_id")))):
        raise unprocessable("answered_on must not be in the future", "answered_on")
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("diaries", diary_id)
        items = json.loads(current.get("things_to_confirm_json") or "[]")
        if item not in items:
            raise unprocessable("item is not one of this diary's things to confirm", "item")
        d = t.get("diaries", diary_id)
        existing = [c for c in t.read("diary_confirmations", {"customer_id": customer_id, "diary_id": diary_id}) if c.get("item") == item]
        if existing:
            raise conflict("this item was already answered; the original answer stays visible")
        cid = "dconf_" + uuid.uuid4().hex
        t.insert("diary_confirmations", {
            "id": cid, "customer_id": customer_id, "diary_id": diary_id, "item": item,
            "answer": str(data["answer"]).strip(), "answered_on": answered_day.isoformat(),
            "answered_by": identity.user_id, "created_at": now_utc().isoformat(),
        })
        confs = t.read("diary_confirmations", {"customer_id": customer_id, "diary_id": diary_id})
        answered = {c.get("item") for c in confs}
        return {"confirmation_id": cid, "diary_id": diary_id, "open_confirmations": [i for i in items if i not in answered]}
    result = run_write(customer_id, f"diary.confirmation:{diary_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "diary.confirmation_answered", resource_type="diary", resource_id=diary_id,
              project_id=diary["project_id"], category="diary", details={"item": item, "answered_on": str(data["answered_on"])})
    return result


@router.post("/api/diaries/{diary_id}/close")
async def close_diary(diary_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["note"])
    diary = store().require_one("diaries", diary_id, identity.customer_id, "diary")
    rbac.require_project_access(identity, diary["project_id"])
    customer_id = identity.customer_id
    note = str(data["note"]).strip()

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("diaries", diary_id)
        if current.get("status") == "closed":
            return {"diary_id": diary_id, "status": "closed", "closed_at": current.get("closed_at"),
                    "open_confirmations": _open_items(customer_id, current, t)}
        now = now_utc().isoformat()
        t.update("diaries", {"status": "closed", "closed_at": now, "closed_by": identity.user_id,
                             "close_note": note, "updated_at": now}, {"id": diary_id})
        return {"diary_id": diary_id, "status": "closed", "closed_at": now,
                "open_confirmations": _open_items(customer_id, t.get("diaries", diary_id), t)}
    result = run_write(customer_id, f"diary.close:{diary_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "diary.closed", resource_type="diary", resource_id=diary_id,
              project_id=diary["project_id"], category="diary", details={"note": note, "open_confirmations": len(result.get("open_confirmations") or [])})
    return result


@router.post("/api/diaries/{diary_id}/corrections")
async def correct_diary(diary_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["field_name", "corrected_value", "reason"])
    field = data["field_name"]
    if field not in DIARY_CORRECTABLE:
        raise unprocessable(f"field_name must be one of: {', '.join(DIARY_CORRECTABLE)}", "field_name")
    diary = store().require_one("diaries", diary_id, identity.customer_id, "diary")
    rbac.require_project_access(identity, diary["project_id"])
    reason = str(data["reason"]).strip()
    if not reason:
        raise unprocessable("reason is required", "reason")
    new_value = data["corrected_value"]
    tz = _tz(diary.get("project_id"))
    if field == "delays":
        new_value = _delays(new_value)
    elif field == "things_to_confirm":
        new_value = _confirm_items(new_value)
    elif field == "diary_date":
        try:
            d = date.fromisoformat(str(new_value)[:10])
        except Exception:
            raise unprocessable("corrected_value must be an ISO date", "corrected_value")
        if d > date.fromisoformat(today_iso(tz)):
            raise unprocessable("diary_date must not be in the future", "corrected_value")
        new_value = d.isoformat()
    elif field == "site_name":
        if not isinstance(new_value, str) or not new_value.strip():
            raise unprocessable("corrected_value must not be blank", "corrected_value")
        new_value = new_value.strip()
    else:
        new_value = _unknown(new_value)
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        current = t.get("diaries", diary_id)
        previous = current.get(field)
        patch: dict[str, Any] = {"updated_at": now_utc().isoformat()}
        if field == "delays":
            patch["delays_json"] = json.dumps(new_value)
            previous = json.loads(current.get("delays_json") or "[]")
        elif field == "things_to_confirm":
            patch["things_to_confirm_json"] = json.dumps(new_value)
            previous = json.loads(current.get("things_to_confirm_json") or "[]")
        else:
            patch[field] = new_value
        if field in ("diary_date", "site_name"):
            new_site = new_value if field == "site_name" else current.get("site_name")
            new_date = new_value if field == "diary_date" else current.get("diary_date")
            clash = [d for d in t.read("diaries", {"customer_id": customer_id, "project_id": current["project_id"],
                                                    "site_name": new_site, "diary_date": new_date})
                     if d["id"] != diary_id]
            if clash:
                raise conflict("another diary already exists for this site_name and diary_date: one diary for one day on one site")
        t.update("diaries", patch, {"id": diary_id})
        cid = "dcorr_" + uuid.uuid4().hex
        t.insert("diary_corrections", {
            "id": cid, "customer_id": customer_id, "diary_id": diary_id, "field_name": field,
            "previous_value": json.dumps(previous) if isinstance(previous, (list, dict)) else (None if previous is None else str(previous)),
            "new_value": json.dumps(new_value) if isinstance(new_value, (list, dict)) else str(new_value),
            "reason": reason, "corrected_by": identity.user_id, "created_at": now_utc().isoformat(),
        })
        return {"correction_id": cid, "diary_id": diary_id, "field_name": field, "previous_value": previous,
                "new_value": new_value, "recalculated": {"field_name": field, "value": new_value}}
    result = run_write(customer_id, f"diary.correction:{diary_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "diary.corrected", resource_type="diary", resource_id=diary_id,
              project_id=diary["project_id"], category="diary", details={"field_name": field, "reason": reason})
    return result
