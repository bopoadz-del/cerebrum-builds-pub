"""Budget versions, self-approval guard, replacement versions and positions."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError, as_decimal, as_whole, decimal_text
from app.money import require_currency
from app.adapters import database_adapter as db


def get_budget(conn, tenant_id: str, budget_id: str) -> dict[str, Any] | None:
    return db.first(
        conn.execute(
            schema.budget_meta.select().where(
                schema.budget_meta.c.tenant_id == tenant_id,
                schema.budget_meta.c.id == budget_id,
            )
        )
    )


def next_version(conn, tenant_id: str) -> int:
    found = db.rows(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == tenant_id)))
    return max([int(b["version"]) for b in found] or [0]) + 1


def create_budget(
    conn,
    tenant_id: str,
    *,
    source: str,
    filename: str,
    sha256: str,
    batch_id: str | None,
    drafter_id: str,
    lines: list[dict[str, Any]],
    budget_id: str | None = None,
) -> dict[str, Any]:
    budget_id = budget_id or db.new_id("budget")
    version = 1
    now = db.now_iso()
    meta_row = {
        "id": budget_id,
        "tenant_id": tenant_id,
        "version": version,
        "status": "draft",
        "replaces_version": None,
        "replaces_budget_id": None,
        "drafter_id": drafter_id,
        "approver_id": None,
        "approval_note": None,
        "source": source,
        "filename": filename,
        "sha256": sha256,
        "batch_id": batch_id,
        "created_at": now,
        "locked_at": None,
        "created_by": drafter_id,
    }
    conn.execute(schema.budget_meta.insert().values(**meta_row))
    for line in lines:
        conn.execute(
            schema.budget_lines.insert().values(
                id=db.new_id("bline"),
                tenant_id=tenant_id,
                budget_id=budget_id,
                row_number=line["row_number"],
                building_code=line["building_code"],
                building_id=line.get("building_id"),
                cost_code=line["cost_code"],
                period=line["period"],
                amount=line["amount"],
                currency=line["currency"],
                active=True,
                created_at=now,
                updated_at=now,
            )
        )
    return meta_row


def lock_budget(conn, budget: dict[str, Any], approver_id: str, note: str) -> dict[str, Any]:
    if budget["status"] != "draft":
        raise ApiError(409, f"budget version {budget['version']} is already {budget['status']}")
    if budget["drafter_id"] == approver_id:
        raise ApiError(409, "a budget must be locked by somebody other than the person who drafted it", field="approved_by")
    now = db.now_iso()
    conn.execute(
        schema.budget_meta.update()
        .where(schema.budget_meta.c.id == budget["id"], schema.budget_meta.c.status == "draft")
        .values(status="locked", approver_id=approver_id, approval_note=note, locked_at=now)
    )
    return {**budget, "status": "locked", "approver_id": approver_id, "approval_note": note, "locked_at": now}


def create_new_version(conn, tenant_id: str, old: dict[str, Any], drafter_id: str, note: str) -> dict[str, Any]:
    if old["status"] not in ("locked", "draft"):
        raise ApiError(409, f"a new version can only be made from a locked or draft budget (this one is {old['status']})")
    new_id = db.new_id("budget")
    version = max(next_version(conn, tenant_id), int(old["version"]) + 1)
    now = db.now_iso()
    row = {
        "id": new_id,
        "tenant_id": tenant_id,
        "version": version,
        "status": "draft",
        "replaces_version": int(old["version"]),
        "replaces_budget_id": old["id"],
        "drafter_id": drafter_id,
        "approver_id": None,
        "approval_note": None,
        "source": old.get("source"),
        "filename": old.get("filename"),
        "sha256": old.get("sha256"),
        "batch_id": old.get("batch_id"),
        "created_at": now,
        "locked_at": None,
        "created_by": drafter_id,
    }
    conn.execute(schema.budget_meta.insert().values(**row))
    old_lines = db.rows(
        conn.execute(
            schema.budget_lines.select().where(
                schema.budget_lines.c.tenant_id == tenant_id,
                schema.budget_lines.c.budget_id == old["id"],
                schema.budget_lines.c.active.is_(True),
            )
        )
    )
    for line in old_lines:
        conn.execute(
            schema.budget_lines.insert().values(
                id=db.new_id("bline"),
                tenant_id=tenant_id,
                budget_id=new_id,
                row_number=line["row_number"],
                building_code=line["building_code"],
                building_id=line.get("building_id"),
                cost_code=line["cost_code"],
                period=line["period"],
                amount=line["amount"],
                currency=line["currency"],
                active=True,
                created_at=now,
                updated_at=now,
            )
        )
    return {**row, "replaces_version": int(old["version"])}


def latest_versions(conn, tenant_id: str) -> list[dict[str, Any]]:
    budgets = db.rows(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == tenant_id)))
    by_id = {b["id"]: b for b in budgets}

    def root_id(b: dict[str, Any]) -> str:
        current = b
        seen = set()
        while current.get("replaces_budget_id") and current["replaces_budget_id"] in by_id and current["id"] not in seen:
            seen.add(current["id"])
            current = by_id[current["replaces_budget_id"]]
        return current["id"]

    latest: dict[str, dict[str, Any]] = {}
    for b in budgets:
        r = root_id(b)
        if r not in latest or int(b["version"]) > int(latest[r]["version"]):
            latest[r] = b
    return list(latest.values())


def _building_map(conn, tenant_id: str) -> dict[str, dict[str, Any]]:
    return {b["code"].casefold(): b for b in db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id)))}


def position(conn, tenant_id: str, budget_id: str, period: str, owner_codes: set[str] | None = None) -> dict[str, Any]:
    budget = get_budget(conn, tenant_id, budget_id)
    if budget is None:
        raise ApiError(404, "budget not found")
    lines = db.rows(
        conn.execute(
            schema.budget_lines.select().where(
                schema.budget_lines.c.tenant_id == tenant_id,
                schema.budget_lines.c.budget_id == budget_id,
                schema.budget_lines.c.period == period,
                schema.budget_lines.c.active.is_(True),
            )
        )
    )
    if owner_codes is not None:
        lines = [l for l in lines if l["building_code"] in owner_codes]
    budgets = _building_map(conn, tenant_id)
    actuals = db.rows(
        conn.execute(
            schema.cost_entries.select().where(
                schema.cost_entries.c.tenant_id == tenant_id,
                schema.cost_entries.c.period == period,
                schema.cost_entries.c.active.is_(True),
            )
        )
    )
    commitments_raw = db.rows(
        conn.execute(
            schema.budget_commitments.select().where(
                schema.budget_commitments.c.tenant_id == tenant_id,
                schema.budget_commitments.c.period == period,
            )
        )
    )
    if owner_codes is not None:
        actuals = [a for a in actuals if a["building_code"] in owner_codes]
    commitments = []
    for c in commitments_raw:
        building = next((b for b in budgets.values() if b["id"] == c["building_id"]), None)
        if building is None:
            # find even inactive building
            row = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id, schema.buildings.c.id == c["building_id"])))
            building = row
        bcode = building["code"] if building else None
        if owner_codes is not None and bcode not in owner_codes:
            continue
        commitments.append({
            "building_code": bcode,
            "cost_code": c["cost_code"],
            "currency": c["currency"],
            "amount": c["amount"],
        })
    grouped: dict[tuple[str, str, str], dict[str, Decimal]] = {}
    for line in lines:
        key = (line["building_code"], line["cost_code"], line["currency"])
        g = grouped.setdefault(key, {"budget": Decimal("0"), "committed": Decimal("0"), "actual": Decimal("0")})
        g["budget"] += Decimal(line["amount"])
    unallocated: list[dict[str, Any]] = []
    for a in actuals:
        key = (a["building_code"], a["cost_code"], a["currency"])
        if key in grouped:
            grouped[key]["actual"] += Decimal(a["amount"])
        else:
            unallocated.append({
                "source": "actual",
                "building_code": a["building_code"],
                "cost_code": a["cost_code"],
                "currency": a["currency"],
                "amount": float(Decimal(a["amount"])),
            })
    for c in commitments:
        key = (c["building_code"], c["cost_code"], c["currency"])
        if key in grouped:
            grouped[key]["committed"] += Decimal(c["amount"])
        else:
            unallocated.append({
                "source": "commitment",
                "building_code": c["building_code"],
                "cost_code": c["cost_code"],
                "currency": c["currency"],
                "amount": float(Decimal(c["amount"])),
            })
    primary = require_currency()
    out_lines = []
    for (bcode, ccode, cur), g in sorted(grouped.items()):
        remaining = g["budget"] - g["committed"] - g["actual"]
        out_lines.append({
            "building_code": bcode,
            "cost_code": ccode,
            "currency": cur,
            "budget": float(g["budget"]),
            "committed": float(g["committed"]),
            "actual": float(g["actual"]),
            "remaining": float(remaining),
        })
    budget_total = sum((Decimal(str(l["budget"])) for l in out_lines if l["currency"] == primary), Decimal("0"))
    committed_total = sum((Decimal(str(l["committed"])) for l in out_lines if l["currency"] == primary), Decimal("0"))
    actual_total = sum((Decimal(str(l["actual"])) for l in out_lines if l["currency"] == primary), Decimal("0"))
    for u in unallocated:
        if u["currency"] == primary:
            if u["source"] == "actual":
                actual_total += Decimal(str(u["amount"]))
            else:
                committed_total += Decimal(str(u["amount"]))
    remaining_total = budget_total - committed_total - actual_total
    return {
        "budget_id": budget_id,
        "period": period,
        "budget_total": float(budget_total),
        "committed_total": float(committed_total),
        "actual_total": float(actual_total),
        "remaining_total": float(remaining_total),
        "lines": out_lines,
        "unallocated": unallocated,
    }
