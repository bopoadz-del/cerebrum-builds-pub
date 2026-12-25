"""Rental rate catalogue: hand-entered effective-dated hourly, daily and weekly AUD rates per class.

No rate is built in and none is guessed. (tenant, machine_class, effective_from) is unique
for the active row; an entered row is never overwritten, a correcting row supersedes it for
the same effective date while the old row is kept. A lookup gives the latest non-superseded
row on or before the date, or refuses naming the class and the date.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from . import auth, db, money, validation
from .errors import ProductError, conflict, field_error, not_found
from .fleet import MACHINE_CLASSES
from .money import num
from .scope import Viewer, require_owner
from .timeutil import parse_date

router = APIRouter()


def rate_reply(row: dict[str, Any], *, with_created: bool = False) -> dict[str, Any]:
    superseded_by = row.get("superseded_by")
    out = {
        "id": row["id"], "machine_class": row["machine_class"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "effective_from": row["effective_from"],
        "superseded_by": None if not superseded_by else superseded_by,
        "supersedes_id": row.get("supersedes_id"),
    }
    if with_created:
        out["reason"] = row.get("reason")
        out["created_at"] = row.get("created_at")
    return out


def find_rate_or_none(tdb: db.TenantDB, machine_class: str, date_s: str) -> dict[str, Any] | None:
    rows = tdb.read("rates", {
        "machine_class": machine_class, "superseded_by": 0,
        "effective_from": {"<=": date_s},
    }, order="-effective_from", limit=1)
    return rows[0] if rows else None


def find_rate(tdb: db.TenantDB, machine_class: str, date_s: str) -> dict[str, Any]:
    row = find_rate_or_none(tdb, machine_class, date_s)
    if row is None:
        raise ProductError(
            409,
            f"no rental rate is in force for {machine_class} on {date_s}; enter a rate in the catalogue",
            extra={"machine_class": machine_class, "as_of_date": date_s, "code": "rate_missing"},
        )
    return row


@router.post("/rates")
def create_rate(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "rates.manage")
    money.require_aud()
    validation.require_fields(body, ["machine_class", "hourly_rate", "daily_rate", "weekly_rate", "effective_from"])
    machine_class = validation.fixed_set(body.get("machine_class"), "machine_class", MACHINE_CLASSES)
    hourly = validation.need_money(body.get("hourly_rate"), "hourly_rate")
    daily = validation.need_money(body.get("daily_rate"), "daily_rate")
    weekly = validation.need_money(body.get("weekly_rate"), "weekly_rate")
    effective_from = parse_date(body.get("effective_from"), "effective_from").isoformat()
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        existing = tdb.read("rates", {"machine_class": machine_class, "effective_from": effective_from}, limit=1)
        if existing:
            raise ProductError(
                409,
                f"a rate for {machine_class} from {effective_from} was already entered; a rate is never overwritten (use supersede)",
                extra={"field": "effective_from", "current_state": rate_reply(existing[0], with_created=True)},
            )
        rate_id = tdb.insert("rates", {
            "machine_class": machine_class, "hourly_rate": hourly, "daily_rate": daily,
            "weekly_rate": weekly, "effective_from": effective_from, "superseded_by": 0,
            "supersedes_id": None, "reason": None, "created_by": viewer.user_id, "created_at": now,
        })
        row = tdb.get("rates", rate_id)
        tdb.add_version("rate", rate_id, "created", viewer.user_id, now, new_value=rate_reply(row, with_created=True))
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "rate.entered", resource_type="rate", resource_id=rate_id,
              details={"machine_class": machine_class, "effective_from": effective_from,
                       "hourly_rate": money.money_str(hourly), "daily_rate": money.money_str(daily), "weekly_rate": money.money_str(weekly)})
    return {
        "id": row["id"], "machine_class": row["machine_class"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "effective_from": row["effective_from"],
        "superseded_by": None, "created_at": row["created_at"],
    }


@router.get("/rates")
def list_rates(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "rates.manage")
    machine_class = validation.query_or_none(request, "machine_class")
    if machine_class is not None:
        validation.fixed_set(machine_class, "machine_class", MACHINE_CLASSES)
    tdb = db.tenant_db(viewer.tenant_id)
    where = {"machine_class": machine_class} if machine_class else None
    rows = tdb.read("rates", where, order=["machine_class", "-effective_from", "-id"])
    rates = [rate_reply(r, with_created=True) for r in rows]
    return {"rates": rates, "count": len(rates)}


@router.get("/rates/current")
def current_rate(request: Request, viewer: Viewer = Depends(auth.require_viewer)) -> dict[str, Any]:
    require_owner(viewer, "rates.manage")
    machine_class_raw = validation.query_or_none(request, "machine_class")
    date_raw = validation.query_or_none(request, "as_of_date")
    if machine_class_raw is None:
        raise field_error("machine_class", "is required")
    if date_raw is None:
        raise field_error("as_of_date", "is required")
    machine_class = validation.fixed_set(machine_class_raw, "machine_class", MACHINE_CLASSES)
    as_of_date = parse_date(date_raw, "as_of_date").isoformat()
    row = find_rate_or_none(db.tenant_db(viewer.tenant_id), machine_class, as_of_date)
    if row is None:
        # The lookup reports the missing rate plainly and never guesses a figure; a hire of this class
        # stays unpriced on the contract and invoice routes until a rate is entered by hand.
        return {
            "rate_id": None, "machine_class": machine_class,
            "hourly_rate": None, "daily_rate": None, "weekly_rate": None, "effective_from": None,
            "missing": True,
            "message": f"no rental rate is in force for {machine_class} on {as_of_date}; enter a rate in the catalogue",
        }
    return {
        "rate_id": row["id"], "machine_class": row["machine_class"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "effective_from": row["effective_from"],
        "missing": False,
    }


@router.post("/rates/{id}/supersede")
def supersede_rate(id: str, viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    require_owner(viewer, "rates.manage")
    money.require_aud()
    rate_id = validation.parse_id(id, "id")
    validation.require_fields(body, ["hourly_rate", "daily_rate", "weekly_rate", "reason"])
    hourly = validation.need_money(body.get("hourly_rate"), "hourly_rate")
    daily = validation.need_money(body.get("daily_rate"), "daily_rate")
    weekly = validation.need_money(body.get("weekly_rate"), "weekly_rate")
    reason = validation.need_str(body.get("reason"), "reason", max_len=500)
    from .timeutil import now_iso
    from .audit_adapter import log as audit_log

    now = now_iso()
    with db.transaction(viewer.tenant_id) as tdb:
        old = tdb.get("rates", rate_id)
        if not old:
            raise not_found("rate not found")
        if old.get("superseded_by"):
            raise conflict("this rate row has already been superseded", current_state=rate_reply(old, with_created=True))
        # free the active slot (one active row per class and effective date) before the correcting row is added
        tdb.update_id("rates", rate_id, {"superseded_by": -1, "reason": reason})
        new_id = tdb.insert("rates", {
            "machine_class": old["machine_class"], "hourly_rate": hourly, "daily_rate": daily,
            "weekly_rate": weekly, "effective_from": old["effective_from"], "superseded_by": 0,
            "supersedes_id": old["id"], "reason": reason, "created_by": viewer.user_id, "created_at": now,
        })
        tdb.update_id("rates", rate_id, {"superseded_by": new_id, "reason": reason})
        row = tdb.get("rates", new_id)
        tdb.add_version("rate", new_id, "superseded", viewer.user_id, now,
                        old_value=rate_reply(old, with_created=True), new_value=rate_reply(row, with_created=True),
                        reason=reason)
        tdb.bump_chat_version(now)
    audit_log(viewer.tenant_id, viewer.user_id, "rate.superseded", resource_type="rate", resource_id=new_id,
              details={"supersedes_id": rate_id, "machine_class": row["machine_class"], "effective_from": row["effective_from"], "reason": reason})
    return {
        "id": row["id"], "supersedes_id": rate_id, "machine_class": row["machine_class"],
        "hourly_rate": num(row["hourly_rate"]), "daily_rate": num(row["daily_rate"]),
        "weekly_rate": num(row["weekly_rate"]), "effective_from": row["effective_from"],
        "superseded_by": None,
    }
