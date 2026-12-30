"""Adapter over the database Store block.

SQLite under DATA_DIR or DATABASE_URL, one transaction for each
check-and-write, exact decimal helpers, shop_id scoping on every query and
the real health probe.
"""

from __future__ import annotations

import threading
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from factory_stamped.store_blocks import load, run

from app import clock, config, money, schema

_LOCK = threading.Lock()
_DBS: dict[str, Any] = {}
_READY: set[str] = set()


def _database_module():
    return load("database")


def db_target() -> str:
    return config.db_target()


def get_db():
    target = db_target()
    with _LOCK:
        db = _DBS.get(target)
        if db is None:
            Database = _database_module().Database
            db = Database(target)
            _DBS[target] = db
    if target not in _READY:
        with _LOCK:
            if target not in _READY:
                ensure_schema(db)
                _READY.add(target)
    return db


def ensure_schema(db) -> None:
    for table, columns, unique in schema.TABLES:
        db.create_table(table, columns, unique)


def reset_connections() -> None:
    """Forget cached handles (used after DATA_DIR changes)."""
    with _LOCK:
        _DBS.clear()
        _READY.clear()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Conflict(Exception):
    """A write could not be done because another change stood in the way."""


def transaction(fn: Callable[[Any], Any], attempts: int = 6):
    """Run fn(t) inside one store transaction; retry a TryAgain and then conflict."""
    TryAgain = getattr(_database_module(), "TryAgain", None)
    last: Exception | None = None
    for _ in range(attempts):
        db = get_db()
        try:
            with db.transaction() as t:
                return fn(t)
        except Exception as exc:  # noqa: BLE001 - only TryAgain is retried
            if TryAgain is not None and isinstance(exc, TryAgain):
                last = exc
                continue
            raise
    raise Conflict(str(last) if last else "another change was in the way; try again")


def one(db, table: str, where: dict) -> dict | None:
    rows = db.read(table, where, limit=1)
    return rows[0] if rows else None


def rows(db, table: str, where: dict | None = None, order: str | None = None, limit: int | None = None) -> list[dict]:
    return db.read(table, where, order=order, limit=limit)


def insert(db, table: str, values: dict) -> str:
    db.insert(table, values)
    return values.get("id") if isinstance(values, dict) else ""


def update(db, table: str, values: dict, where: dict) -> int:
    return db.update(table, values, where)


def next_reference(db, table: str, shop_id: str, id_col: str, prefix: str) -> str:
    """A shop-unique reference such as BK-0001 or HR-0001."""
    existing = db.count(table, {"shop_id": shop_id})
    for n in range(existing + 1, existing + 500):
        candidate = f"{prefix}-{n:04d}"
        if not one(db, table, {"shop_id": shop_id, "reference": candidate}):
            return candidate
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _parse_stored_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, __import__("datetime").datetime):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    if hasattr(value, "date"):
        return value.date()
    return value


def _parse_stored_amount(value: Any) -> Decimal:
    return money.dec(value)


def effective_hire_values(hire: dict, corrections: list[dict]) -> dict:
    """Overlay the newest effective correction of each hire field (the last counts)."""
    values: dict[str, Any] = {
        "hand_out_date": hire.get("hand_out_date"),
        "due_date": hire.get("due_date"),
        "return_date": hire.get("return_date"),
        "daily_price": money.dec(hire.get("daily_price")),
        "deposit_taken_amount": money.dec(hire.get("deposit_taken_amount")),
        "hand_out_condition": hire.get("hand_out_condition") or "",
        "return_condition": hire.get("return_condition"),
    }
    latest: dict[str, dict] = {}
    for c in corrections:
        if c.get("record_type") != "hire" or c.get("status") != "effective":
            continue
        latest[c["field"]] = c
    for field, c in latest.items():
        if field in ("hand_out_date", "due_date", "return_date"):
            values[field] = _parse_stored_date(c.get("new_value"))
        elif field in ("daily_price", "deposit_taken_amount"):
            values[field] = _parse_stored_amount(c.get("new_value"))
        elif field in ("hand_out_condition", "return_condition"):
            values[field] = c.get("new_value")
    return values


def hire_corrections(db, shop_id: str, hire_id: str) -> list[dict]:
    """All corrections belonging to a hire, oldest first."""
    own = db.read("corrections", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    return [c for c in own if c.get("record_type") == "hire" or c.get("damage_id")]


def damage_charge(db, damage: dict, hire_status: str | None = None) -> Decimal:
    """The cost a damage contributes now.

    Only the manager-approved current cost counts.  A changed cost or added
    evidence creates a new pending version and marks the earlier approval
    superseded, so nothing is charged for that damage until the manager
    approves the current version again.  Never approved or refused is zero.
    On a locked hire (closed or closed_lost) the approved figure already
    settled stands while a correction is still pending, so the settled and
    owed amounts change only after the new version is approved.
    """
    status = damage.get("status")
    if status == "approved":
        return money.dec(damage.get("cost_aed")).quantize(money.TWO)
    if status == "refused":
        return Decimal("0.00")
    if status == "pending" and hire_status in ("closed", "closed_lost"):
        versions = db.read("damage_versions", {"shop_id": damage.get("shop_id"), "damage_id": damage["damage_id"]}, order="id")
        approved = [v for v in versions if v.get("approved_by")]
        if approved:
            return money.dec(approved[-1].get("cost_aed")).quantize(money.TWO)
    return Decimal("0.00")


def damage_total_for(db, shop_id: str, hire_id: str) -> Decimal:
    hire = one(db, "hires", {"shop_id": shop_id, "hire_id": hire_id}) or {}
    damages = db.read("damages", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    total = Decimal("0.00")
    for d in damages:
        total += damage_charge(db, d, hire.get("status"))
    return total.quantize(money.TWO)


def approved_waiver_for(db, shop_id: str, hire_id: str) -> dict | None:
    waivers = db.read("waiver_requests", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    approved = [w for w in waivers if w.get("status") == "approved"]
    return approved[-1] if approved else None


def hire_snapshot(db, shop_id: str, hire_id: str, include_closed_lost_end: bool = True) -> dict | None:
    hire = one(db, "hires", {"shop_id": shop_id, "hire_id": hire_id})
    if hire is None:
        return None
    corrections = db.read("corrections", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    effective = effective_hire_values(hire, corrections)
    damages = db.read("damages", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    damage_total = Decimal("0.00")
    for d in damages:
        damage_total += damage_charge(db, d, hire.get("status"))
    damage_total = damage_total.quantize(money.TWO)
    waiver = approved_waiver_for(db, shop_id, hire_id)
    settlement = one(db, "settlements", {"shop_id": shop_id, "hire_id": hire_id})
    payments = db.read("owed_payments", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    offsets = db.read("write_offs", {"shop_id": shop_id, "hire_id": hire_id}, order="id")
    paid = sum((money.dec(p.get("amount")) for p in payments), Decimal("0.00"))
    written_off = sum((money.dec(w.get("amount")) for w in offsets), Decimal("0.00"))
    figures = money.hire_figures(
        hand_out_date=effective["hand_out_date"],
        due_date=effective["due_date"],
        daily_price=effective["daily_price"],
        deposit_taken=effective["deposit_taken_amount"],
        return_date=effective["return_date"],
        status=hire.get("status") or "",
        lost_date=hire.get("lost_date") if include_closed_lost_end else None,
        today=clock.today(),
        waiver_requested=money.dec(waiver.get("waived_amount")) if waiver else None,
        damage_total=damage_total,
        settlement=settlement,
        owed_paid=paid,
        owed_written_off=written_off,
    )
    return {
        "hire": hire,
        "effective": effective,
        "figures": figures,
        "damages": damages,
        "damage_total": damage_total,
        "waiver": waiver,
        "settlement": settlement,
        "payments": payments,
        "write_offs": offsets,
        "paid": paid,
        "written_off": written_off,
        "corrections": corrections,
    }


def health_probe() -> bool:
    """Ask the store through the database block; unreachable is unhealthy."""
    try:
        answer = run("database", action="health", input={"action": "health"})
    except Exception:  # noqa: BLE001 - any failure means the store did not answer
        return False
    if not isinstance(answer, dict):
        return False
    return answer.get("status") == "ok" and bool(answer.get("healthy"))


def booking_effective_status(booking: dict, today: date | None = None) -> str:
    """A booked booking whose to_date has passed with no hand-out is expired."""
    status = booking.get("status") or "booked"
    if status == "booked":
        end = _parse_stored_date(booking.get("to_date"))
        day = today or clock.today()
        if end is not None and end < day:
            return "expired"
    return status


def booking_taken_days(booking: dict) -> list[str]:
    start = _parse_stored_date(booking.get("from_date"))
    end = _parse_stored_date(booking.get("to_date"))
    if start is None or end is None:
        return []
    return [d.isoformat() for d in _days(start, end)]


def _days(start: date, end: date) -> list[date]:
    out = []
    d = start
    while d <= end:
        out.append(d)
        d = date.fromordinal(d.toordinal() + 1)
    return out
