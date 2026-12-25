"""Contractor covers: status on a day, required-cover evaluation and running-out lists."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError
from app.adapters import database_adapter as db


def cover_status(cover: dict[str, Any], day: date) -> str:
    if not cover.get("active", True):
        return "withdrawn"
    withdrawn_from = cover.get("withdrawn_from")
    if withdrawn_from and str(withdrawn_from) <= day.isoformat():
        return "withdrawn"
    if day < date.fromisoformat(str(cover["valid_from"])):
        return "not_yet_valid"
    if day > date.fromisoformat(str(cover["valid_to"])):
        return "expired"
    return "in_force"


def list_covers(conn, tenant_id: str, contractor_id: str | None = None) -> list[dict[str, Any]]:
    stmt = schema.contractor_covers.select().where(schema.contractor_covers.c.tenant_id == tenant_id)
    if contractor_id:
        stmt = stmt.where(schema.contractor_covers.c.contractor_id == contractor_id)
    return db.rows(conn.execute(stmt.order_by(schema.contractor_covers.c.valid_to)))


def list_required(conn, tenant_id: str, contractor_id: str) -> list[dict[str, Any]]:
    return db.rows(
        conn.execute(
            schema.required_covers.select()
            .where(
                schema.required_covers.c.tenant_id == tenant_id,
                schema.required_covers.c.contractor_id == contractor_id,
            )
            .order_by(schema.required_covers.c.kind)
        )
    )


def _norm_name(value: str | None) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def evaluate_required(
    conn,
    tenant_id: str,
    contractor_id: str,
    day: date,
) -> list[dict[str, Any]]:
    covers = list_covers(conn, tenant_id, contractor_id)
    required = list_required(conn, tenant_id, contractor_id)
    results: list[dict[str, Any]] = []
    for req in required:
        kind = req["kind"]
        same_kind = [c for c in covers if _norm_name(c["kind"]) == _norm_name(kind)]
        chosen: dict[str, Any] | None = None
        for c in sorted(same_kind, key=lambda x: (str(x.get("valid_to") or ""), str(x.get("valid_from") or "")), reverse=True):
            if cover_status(c, day) == "in_force":
                chosen = c
                break
        if chosen is None:
            if not same_kind:
                status = "missing"
                cover_id = None
            else:
                statuses = [cover_status(c, day) for c in same_kind]
                if "expired" in statuses:
                    status = "expired"
                elif "not_yet_valid" in statuses:
                    status = "not_yet_valid"
                elif "withdrawn" in statuses:
                    status = "withdrawn"
                else:
                    status = "missing"
                cover_id = same_kind[0]["id"]
            results.append({
                "id": req["id"],
                "kind": kind,
                "min_sum": float(Decimal(req["min_sum"])),
                "currency": req["currency"],
                "insured_name": req.get("insured_name"),
                "status": status,
                "cover_id": cover_id,
                "file_id": None,
                "message": f"required cover {kind!r} is {status.replace('_', ' ')}",
            })
            continue
        # Compare currency, name and sum in that order.
        status = "in_force"
        message = "in force"
        if str(chosen.get("currency") or "").upper() != str(req["currency"]).upper():
            status = "wrong_currency"
            message = f"policy currency is {chosen.get('currency')}, required {req['currency']}"
        elif req.get("insured_name") and _norm_name(chosen.get("insured")) != _norm_name(req.get("insured_name")):
            status = "wrong_name"
            message = f"policy names {chosen.get('insured')!r}, required {req.get('insured_name')!r}"
        elif chosen.get("sum") is not None and Decimal(str(chosen["sum"])) < Decimal(str(req["min_sum"])):
            status = "below_required_sum"
            message = f"sum {chosen['sum']} is below required {req['min_sum']} {req['currency']}"
        results.append({
            "id": req["id"],
            "kind": kind,
            "min_sum": float(Decimal(req["min_sum"])),
            "currency": req["currency"],
            "insured_name": req.get("insured_name"),
            "status": status,
            "cover_id": chosen["id"],
            "file_id": chosen.get("file_id"),
            "message": message,
        })
    return results


def is_eligible(conn, tenant_id: str, contractor_id: str, day: date) -> tuple[bool, list[dict[str, Any]]]:
    evaluated = evaluate_required(conn, tenant_id, contractor_id, day)
    failing = [e for e in evaluated if e["status"] != "in_force"]
    return (len(failing) == 0), failing


def running_out(
    conn,
    tenant_id: str,
    day: date,
    within_days: int,
    contractor_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    if within_days < 0:
        raise ApiError(422, "within_days must be 0 or more", field="within_days")
    end = day + timedelta(days=within_days)
    covers = list_covers(conn, tenant_id)
    out = []
    for cover in covers:
        if contractor_ids is not None and cover["contractor_id"] not in contractor_ids:
            continue
        valid_to = date.fromisoformat(str(cover["valid_to"]))
        status = cover_status(cover, day)
        if status in ("withdrawn", "expired"):
            continue
        if day <= valid_to <= end:
            item = dict(cover)
            item["status"] = status
            item["days_left"] = (valid_to - day).days
            out.append(item)
    return out
