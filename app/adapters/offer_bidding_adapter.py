"""offer_bidding adapter for Handy's contractor bids.

Adapts the block's place / accept / decline / rank operations: an AED amount,
an estimated duration in days and an optional note are validated fail-closed;
only an active bid can be accepted; open offers are ranked deterministically by
price then duration.  Handy persists bids itself (app/bids.py) and runs the
certificate gate and money hold around acceptance.
"""

from __future__ import annotations

from .. import money
from ..models import require_text, unprocessable


def validate_bid(data: dict, existing: dict | None = None, *, require_amount: bool = True) -> dict:
    merged = {}
    if existing is not None:
        for key in ("amount_aed", "currency", "duration_days", "note"):
            merged[key] = existing[key]
    merged.update({k: v for k, v in data.items() if v is not None})

    if require_amount and ("amount_aed" not in data or data.get("amount_aed") is None):
        raise unprocessable("amount_aed", "field is required")
    if "currency" not in data or data.get("currency") is None or (
        isinstance(data.get("currency"), str) and not data["currency"].strip()
    ):
        raise unprocessable("currency", "field is required")
    if "amount_aed" not in merged or merged.get("amount_aed") is None or (
        isinstance(merged.get("amount_aed"), str) and not merged["amount_aed"].strip()
    ):
        raise unprocessable("amount_aed", "field is required")
    try:
        amount = money.parse_money(merged.get("amount_aed"), "amount_aed", positive=True)
    except money.MoneyError as exc:
        raise unprocessable(exc.field, exc.reason)
    try:
        currency = money.validate_currency(merged.get("currency"), "currency")
    except money.MoneyError as exc:
        raise unprocessable(exc.field, exc.reason)
    if existing is None and "duration_days" not in data:
        raise unprocessable("duration_days", "field is required")
    duration_raw = merged.get("duration_days")
    if duration_raw is None:
        raise unprocessable("duration_days", "field is required")
    if isinstance(duration_raw, bool) or not isinstance(duration_raw, int):
        if isinstance(duration_raw, str) and duration_raw.strip().isdigit():
            duration_raw = int(duration_raw.strip())
        else:
            raise unprocessable("duration_days", "must be a whole number of days")
    if duration_raw < 1 or duration_raw > 365:
        raise unprocessable("duration_days", "must be between 1 and 365 days")
    note = merged.get("note")
    if note is not None:
        if not isinstance(note, str):
            raise unprocessable("note", "must be text")
        note = note.strip()[:2000] or None
    return {
        "amount_aed": f"{amount:.2f}",
        "currency": currency,
        "duration_days": int(duration_raw),
        "note": note,
    }


def can_accept(bid) -> bool:
    return bid is not None and bid["status"] == "active"


def rank_offers(rows) -> list:
    status_order = {"active": 0, "awarded": 1, "rejected": 2, "withdrawn": 3, "cancelled": 4}

    def key(row):
        return (
            status_order.get(row["status"], 9),
            money.to_decimal(row["amount_aed"]),
            row["duration_days"],
            row["created_at"],
        )

    return sorted(rows, key=key)


def run(operation: str, **kwargs):
    if operation == "place":
        return {"valid": True, "normalized": validate_bid(kwargs.get("input") or {})}
    if operation in ("accept", "decline", "status"):
        bid = kwargs.get("bid")
        status = bid["status"] if bid is not None else None
        if operation == "accept":
            return {"accepted": can_accept(bid), "status": status}
        return {"status": status}
    if operation == "rank":
        return {"offers": [dict(r) for r in rank_offers(kwargs.get("rows") or [])]}
    raise ValueError(f"unknown offer_bidding operation: {operation}")
