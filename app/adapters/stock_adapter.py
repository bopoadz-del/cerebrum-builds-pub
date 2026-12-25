"""Stock position: low, below zero, count differences and no-movement rows."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app import config, schema
from app.adapters import database_adapter as db


def position(conn, tenant_id: str, allowed_pairs: set[tuple[str, str]] | None = None) -> dict[str, Any]:
    parts = {p["id"]: p for p in db.rows(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant_id)))}
    stores = {s["id"]: s for s in db.rows(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant_id)))}
    levels = db.rows(
        conn.execute(
            schema.stock_levels.select()
            .where(schema.stock_levels.c.tenant_id == tenant_id)
            .order_by(schema.stock_levels.c.part_id, schema.stock_levels.c.store_id)
        )
    )
    movements = db.rows(
        conn.execute(
            schema.stock_movements.select()
            .where(schema.stock_movements.c.tenant_id == tenant_id)
            .order_by(schema.stock_movements.c.created_at)
        )
    )
    last_by_key: dict[tuple[str, str], str] = {}
    for m in movements:
        last_by_key[(m["part_id"], m["store_id"])] = m["created_at"]
    if allowed_pairs is not None:
        levels = [l for l in levels if (l["part_id"], l["store_id"]) in allowed_pairs]
    low_days = config.stock_cover_low_days()
    diff_percent = config.stock_count_diff_percent()
    from app.money import business_now
    now = business_now()
    rows: list[dict[str, Any]] = []
    low_stock: list[dict[str, Any]] = []
    below_zero: list[dict[str, Any]] = []
    count_differences: list[dict[str, Any]] = []
    no_movement: list[dict[str, Any]] = []
    for level in levels:
        part = parts.get(level["part_id"])
        store = stores.get(level["store_id"])
        last_at = level.get("last_movement_at") or last_by_key.get((level["part_id"], level["store_id"]))
        row = {
            "id": level["id"],
            "part_id": level["part_id"],
            "part_code": part["code"] if part else None,
            "part_name": part["name"] if part else None,
            "part_active": bool(part["active"]) if part else False,
            "store_id": level["store_id"],
            "store_code": store["code"] if store else None,
            "store_name": store["name"] if store else None,
            "store_active": bool(store["active"]) if store else False,
            "on_hand": int(level["on_hand"]),
            "reorder_point": int(level["reorder_point"]),
            "safety_stock": int(level["safety_stock"]),
            "last_count": level.get("last_count"),
            "current_count": level.get("current_count"),
            "last_movement_at": last_at,
            "usable": bool(part and store and part["active"] and store["active"]),
        }
        rows.append(row)
        if row["on_hand"] <= row["reorder_point"] or row["on_hand"] <= row["safety_stock"]:
            low_stock.append(row)
        if row["on_hand"] < 0:
            below_zero.append(row)
        if row.get("current_count") is not None:
            diff = int(row["current_count"]) - row["on_hand"]
            if diff != 0:
                pct = abs(diff) * 100.0 / max(1, abs(row["on_hand"]))
                if pct >= diff_percent:
                    item = dict(row)
                    item["count_difference"] = diff
                    item["difference_percent"] = round(pct, 2)
                    count_differences.append(item)
        stale = last_at is None
        if last_at:
            try:
                when_day = datetime.fromisoformat(last_at).date()
                stale = (now.date() - when_day).days > low_days
            except Exception:  # noqa: BLE001
                stale = True
        if stale:
            no_movement.append(row)
    return {
        "rows": rows,
        "low_stock": low_stock,
        "below_zero": below_zero,
        "count_differences": count_differences,
        "no_movement": no_movement,
    }
