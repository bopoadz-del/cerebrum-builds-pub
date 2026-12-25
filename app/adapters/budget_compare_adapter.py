"""Compare exact budget, committed and actual figures by building, cost code and currency."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError
from app.money import require_currency
from app.adapters import database_adapter as db
from app.adapters import budget_adapter


def _known_buildings(conn, tenant_id: str) -> dict[str, dict[str, Any]]:
    return {b["code"]: b for b in db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id)))}


def compare(
    conn,
    tenant_id: str,
    period: str,
    building_code: str | None = None,
    owner_codes: set[str] | None = None,
) -> dict[str, Any]:
    latest = budget_adapter.latest_versions(conn, tenant_id)
    latest_ids = [b["id"] for b in latest]
    budget_lines: list[dict[str, Any]] = []
    if latest_ids:
        budget_lines = db.rows(
            conn.execute(
                schema.budget_lines.select().where(
                    schema.budget_lines.c.tenant_id == tenant_id,
                    schema.budget_lines.c.budget_id.in_(latest_ids),
                    schema.budget_lines.c.period == period,
                    schema.budget_lines.c.active.is_(True),
                )
            )
        )
    actuals = db.rows(
        conn.execute(
            schema.cost_entries.select().where(
                schema.cost_entries.c.tenant_id == tenant_id,
                schema.cost_entries.c.period == period,
                schema.cost_entries.c.active.is_(True),
            )
        )
    )
    buildings_by_id = {b["id"]: b for b in _known_buildings(conn, tenant_id).values()}
    commitments_raw = db.rows(
        conn.execute(
            schema.budget_commitments.select().where(
                schema.budget_commitments.c.tenant_id == tenant_id,
                schema.budget_commitments.c.period == period,
            )
        )
    )
    commitments = []
    for c in commitments_raw:
        b = buildings_by_id.get(c["building_id"])
        commitments.append({
            "building_code": b["code"] if b else None,
            "cost_code": c["cost_code"],
            "currency": c["currency"],
            "amount": Decimal(c["amount"]),
            "building_id": c["building_id"],
        })
    if building_code:
        target = building_code
        budget_lines = [l for l in budget_lines if l["building_code"] == target]
        actuals = [a for a in actuals if a["building_code"] == target]
        commitments = [c for c in commitments if c["building_code"] == target]
    elif owner_codes is not None:
        budget_lines = [l for l in budget_lines if l["building_code"] in owner_codes]
        actuals = [a for a in actuals if a["building_code"] in owner_codes]
        commitments = [c for c in commitments if c["building_code"] in owner_codes]

    grouped: dict[tuple[str, str, str], dict[str, Decimal]] = {}
    for line in budget_lines:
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
                "amount": float(c["amount"]),
            })
    primary = require_currency()
    lines = []
    for (bcode, ccode, cur), g in sorted(grouped.items()):
        variance = g["budget"] - g["actual"]
        if g["budget"] > 0:
            variance_percent = (variance / g["budget"] * Decimal("100"))
        else:
            variance_percent = Decimal("0") if g["actual"] == 0 else Decimal("-100")
        lines.append({
            "building_code": bcode,
            "cost_code": ccode,
            "currency": cur,
            "budget_total": float(g["budget"]),
            "committed_total": float(g["committed"]),
            "actual_total": float(g["actual"]),
            "variance": float(variance),
            "variance_percent": round(float(variance_percent), 2),
            "over_budget": bool(g["actual"] > g["budget"]),
        })
    budget_total = sum((Decimal(str(l["budget_total"])) for l in lines if l["currency"] == primary), Decimal("0"))
    committed_total = sum((Decimal(str(l["committed_total"])) for l in lines if l["currency"] == primary), Decimal("0"))
    actual_total = sum((Decimal(str(l["actual_total"])) for l in lines if l["currency"] == primary), Decimal("0"))
    for u in unallocated:
        if u["currency"] == primary:
            if u["source"] == "actual":
                actual_total += Decimal(str(u["amount"]))
            else:
                committed_total += Decimal(str(u["amount"]))
    variance = budget_total - actual_total
    variance_percent = (variance / budget_total * Decimal("100")) if budget_total > 0 else (Decimal("0") if actual_total == 0 else Decimal("-100"))
    return {
        "building_code": building_code or "",
        "period": period,
        "budget_total": float(budget_total),
        "committed_total": float(committed_total),
        "actual_total": float(actual_total),
        "variance": float(variance),
        "variance_percent": round(float(variance_percent), 2),
        "over_budget": bool(actual_total > budget_total),
        "lines": lines,
        "unallocated": unallocated,
    }


def over_budget_buildings(conn, tenant_id: str, period: str, threshold_percent: float | None = None, owner_codes: set[str] | None = None) -> list[dict[str, Any]]:
    data = compare(conn, tenant_id, period, owner_codes=owner_codes)
    by_building: dict[str, dict[str, Decimal]] = {}
    for line in data["lines"]:
        b = line["building_code"]
        entry = by_building.setdefault(b, {"budget": Decimal("0"), "actual": Decimal("0"), "committed": Decimal("0")})
        if line["currency"] == require_currency():
            entry["budget"] += Decimal(str(line["budget_total"]))
            entry["actual"] += Decimal(str(line["actual_total"]))
            entry["committed"] += Decimal(str(line["committed_total"]))
    for u in data["unallocated"]:
        if u.get("building_code") and u["currency"] == require_currency() and u["source"] == "actual":
            b = u["building_code"]
            by_building.setdefault(b, {"budget": Decimal("0"), "actual": Decimal("0"), "committed": Decimal("0")})
            by_building[b]["actual"] += Decimal(str(u["amount"]))
    out = []
    for b, vals in sorted(by_building.items()):
        budget, actual = vals["budget"], vals["actual"]
        if budget > 0:
            over_percent = (actual - budget) / budget * Decimal("100")
        else:
            over_percent = Decimal("100") if actual > 0 else Decimal("0")
        is_over = actual > budget if threshold_percent is None else over_percent > Decimal(str(threshold_percent))
        if is_over and actual > 0:
            out.append({
                "building_code": b,
                "budget_total": float(budget),
                "committed_total": float(vals["committed"]),
                "actual_total": float(actual),
                "variance_percent": round(float(over_percent), 2),
                "over_percent": round(float(over_percent), 2),
            })
    return out
