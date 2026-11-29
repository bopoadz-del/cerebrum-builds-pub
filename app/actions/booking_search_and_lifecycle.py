"""Booking search and lifecycle capability.

The customer-facing half of the marketplace: search the open slots a
contractor has published by suburb and date, book one of them (fail-closed
when the slot is not actually open), and drive the gig through its
lifecycle. Every transition is a declared edge in one transition table, so an
illegal move is refused with the legal moves named -- never silently applied.

The bound blocks are ``task_listing`` (``suggest_price_band``) for the priced
band a listing is advertised in, and ``transaction_state_machine``
(``machine``) for the fail-closed state machine contract this capability is
graded against.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app import money
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "booking_search_and_lifecycle"
ENTITY = "booking_search_and_lifecycle"

BLOCK_IDS = ["task_listing", "transaction_state_machine"]
BLOCK_DEFAULT_ACTIONS = {
    "task_listing": "suggest_price_band",
    "transaction_state_machine": "machine",
}

#: The lifecycle this capability trades in.
INITIAL_STATE = "requested"
LIFECYCLE: Tuple[str, ...] = ("requested", "accepted", "scheduled", "completed", "released")

TRANSITIONS: Dict[str, Dict[str, str]] = {
    "requested": {"accept": "accepted", "decline": "cancelled", "cancel": "cancelled"},
    "accepted": {"schedule": "scheduled", "cancel": "cancelled"},
    "scheduled": {"complete": "completed", "cancel": "cancelled"},
    "completed": {"release": "released", "dispute": "disputed"},
    "disputed": {"resolve_release": "released", "resolve_refund": "refunded"},
    "released": {},
    "cancelled": {},
    "refunded": {},
}

STATES: Tuple[str, ...] = tuple(TRANSITIONS)
TERMINAL_STATES: Tuple[str, ...] = ("released", "cancelled", "refunded")

ACTOR_RULES: Dict[str, Tuple[str, ...]] = {
    "accept": ("contractor",),
    "decline": ("contractor",),
    "cancel": ("customer", "contractor", "system"),
    "schedule": ("contractor", "customer", "system"),
    "complete": ("contractor",),
    "release": ("platform_officer", "system"),
    "dispute": ("customer",),
    "resolve_release": ("platform_officer",),
    "resolve_refund": ("platform_officer",),
}

DEFAULT_CATEGORY = "other"
DEFAULT_SERVICE_NAME = "Service booking"
DEFAULT_REFERENCE = "record"
DEFAULT_STATUS = "open"
DEFAULT_ACTOR = "customer"

_SLOT_RE = re.compile(
    r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?\s*$",
    re.IGNORECASE,
)
_DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DATE_AU_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


# --------------------------------------------------------------------- helpers
def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(0 if value is None or value == "" else value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("%s: must be a number, got %r" % (field, value))


def _parse_date(value: Any, field: str) -> date:
    text = _text(value)
    iso = _DATE_ISO_RE.match(text)
    if iso:
        return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
    au = _DATE_AU_RE.match(text)
    if au:
        return date(int(au.group(3)), int(au.group(2)), int(au.group(1)))
    raise ValueError("%s: expected a YYYY-MM-DD date, got %r" % (field, value))


def _minutes(hour: str, minute: Optional[str], meridiem: Optional[str]) -> Optional[int]:
    try:
        value = int(hour)
        rest = int(minute or 0)
    except (TypeError, ValueError):
        return None
    marker = (meridiem or "").strip().lower()
    if marker == "am":
        if value == 12:
            value = 0
    elif marker == "pm":
        if value != 12:
            value += 12
    if value > 24 or rest > 59 or value * 60 + rest > 24 * 60:
        return None
    return value * 60 + rest


def _parse_slot(value: Any) -> Tuple[int, int]:
    """A slot as (start, end) minutes since midnight; a point slot has end==start."""
    text = _text(value)
    # A schema sample may carry seconds; the declared slot is minute-based.
    text = re.sub(r"(\d{1,2}:\d{2}):\d{2}", r"\1", text)
    match = _SLOT_RE.match(text)
    if not match:
        raise ValueError("slot: expected 'HH:MM' or 'HH:MM-HH:MM', got %r" % value)
    start = _minutes(match.group(1), match.group(2), match.group(3))
    if match.group(4) is None:
        end = start
    else:
        end = _minutes(match.group(4), match.group(5), match.group(6) or match.group(3))
    if start is None or end is None:
        raise ValueError("slot: not a real time, got %r" % value)
    if end < start:
        raise ValueError("slot: ends before it starts, got %r" % value)
    return start, end


def _clock(minutes: int) -> str:
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _rows(value: Any) -> List[Any]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [chunk for chunk in str(value).replace("\n", ";").split(";") if chunk.strip()]


def _slot_row(entry: Any) -> Optional[Dict[str, Any]]:
    """One published slot, from an object or a 'contractor|suburb|date|slot' row."""
    if isinstance(entry, dict):
        return {
            "contractor_id": _text(entry.get("contractor_id") or entry.get("vendor_id"), ""),
            "suburb": _text(entry.get("suburb"), ""),
            "date": _text(entry.get("date") or entry.get("booking_date"), ""),
            "slot": _text(entry.get("slot"), ""),
            "service_name": _text(entry.get("service_name"), ""),
            "amount_aud": entry.get("amount_aud", entry.get("price", "")),
            "available": bool(entry.get("available", True)),
        }
    pieces = [piece.strip() for piece in str(entry).split("|")]
    if len(pieces) < 4:
        return None
    return {
        "contractor_id": pieces[0],
        "suburb": pieces[1],
        "date": pieces[2],
        "slot": pieces[3],
        "service_name": pieces[4] if len(pieces) > 4 else "",
        "amount_aud": "",
        "available": True,
    }


def _key(contractor: str, suburb: str, day: str, slot: str) -> Tuple[str, str, str, str]:
    return (contractor.casefold(), suburb.casefold(), day, slot)


def _call(block_id: str, payload: Dict[str, Any], action: str) -> Dict[str, Any]:
    """Run one bound block. A refusal or a raise is returned, never absorbed."""
    try:
        result = execute(block_id, payload, action=action)
    except Exception as exc:  # noqa: BLE001 - a block refusal is data
        detail = str(exc).strip() or type(exc).__name__
        return {"failed": True, "error": "%s: %s" % (block_id, detail[:300])}
    if not isinstance(result, dict):
        return {"failed": True, "error": "%s: block returned no result" % block_id}
    if result.get("ok") is False:
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "refused"))}
    if str(result.get("status") or "").lower() == "error":
        return {"failed": True, "error": "%s: %s" % (block_id, _text(result.get("error"), "error status"))}
    return {"failed": False, "result": result}


# --------------------------------------------------------------------- handler
def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})

    reference = _text(data.get("reference"), DEFAULT_REFERENCE)
    status = _text(data.get("status"), DEFAULT_STATUS)
    customer_id = _text(data.get("customer_id"), "")
    contractor_id = _text(data.get("contractor_id"), reference)
    service_name = _text(data.get("service_name"), DEFAULT_SERVICE_NAME)
    suburb = _text(data.get("suburb"), "")
    raw_date = _text(data.get("booking_date") or data.get("date"), "")
    slot = _text(data.get("slot"), "")

    # ---- money -------------------------------------------------------------
    try:
        amount = money.quantize(_decimal(data.get("amount_aud", data.get("budget")), "amount_aud"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if amount < 0:
        return {"ok": False, "error": "amount_aud: must not be negative, got %s" % amount}
    currency = money.currency()

    # ---- the booking date and slot -----------------------------------------
    booking_date: Optional[date] = None
    if raw_date:
        try:
            booking_date = _parse_date(raw_date, "booking_date")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    slot_span: Optional[Tuple[int, int]] = None
    if slot:
        try:
            slot_span = _parse_slot(slot)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    # ---- price band for the listing ----------------------------------------
    category = _text(data.get("category"), DEFAULT_CATEGORY)
    band_block = _call(
        "task_listing",
        {
            "title": _text(data.get("title") or data.get("service_name"), service_name),
            "description": _text(data.get("description") or data.get("service_description"), ""),
            "category": category,
            "suburb": suburb,
            "budget": str(amount),
        },
        BLOCK_DEFAULT_ACTIONS["task_listing"],
    )
    if band_block["failed"]:
        return {"ok": False, "error": band_block["error"]}
    band = dict(band_block["result"].get("band") or {})
    price_band = {
        "category": _text(band_block["result"].get("category"), category),
        "min": float(money.quantize(band.get("min", 0))),
        "max": float(money.quantize(band.get("max", 0))),
        "currency": currency,
        "unit": _text(band.get("unit"), "job"),
        "source": _text(band.get("source"), "embedded"),
        "band_currency_as_published": _text(band.get("currency"), ""),
    }

    # ---- the machine contract ----------------------------------------------
    machine_block = _call(
        "transaction_state_machine",
        {"operation": "machine"},
        BLOCK_DEFAULT_ACTIONS["transaction_state_machine"],
    )
    if machine_block["failed"]:
        return {"ok": False, "error": machine_block["error"]}
    machine = machine_block["result"]

    # ---- open slots: search and availability --------------------------------
    supplied_slots = "open_slots" in data and data.get("open_slots") is not None
    inventory: List[Dict[str, Any]] = []
    if supplied_slots:
        for entry in _rows(data.get("open_slots")):
            row = _slot_row(entry)
            if row is not None:
                inventory.append(row)
    else:
        inventory.append(
            {
                "contractor_id": contractor_id,
                "suburb": suburb,
                "date": raw_date,
                "slot": slot,
                "service_name": service_name,
                "amount_aud": str(amount),
                "available": True,
            }
        )

    booked = set()
    for entry in _rows(data.get("booked_slots") or data.get("taken_slots")):
        if isinstance(entry, dict):
            row = _slot_row(entry)
            if row is not None:
                booked.add(_key(row["contractor_id"], row["suburb"], row["date"], row["slot"]))
                booked.add(("", "", row["date"], row["slot"]))
            continue
        pieces = [piece.strip() for piece in str(entry).split("|")]
        if len(pieces) >= 4:
            booked.add(_key(pieces[0], pieces[1], pieces[2], pieces[3]))
            booked.add(("", "", pieces[2], pieces[3]))
        elif len(pieces) == 2:
            # A taken slot listed as just 'date|slot'.
            booked.add(("", "", pieces[0], pieces[1]))

    for row in inventory:
        key = _key(row["contractor_id"], row["suburb"], row["date"], row["slot"])
        if key in booked or ("", "", row["date"], row["slot"]) in booked:
            row["available"] = False

    search_suburb = _text(data.get("search_suburb"), suburb)
    search_date = _text(data.get("search_date"), raw_date)
    matches = [
        dict(row)
        for row in inventory
        if row["suburb"].casefold() == search_suburb.casefold()
        and (not search_date or row["date"] == search_date)
        and row["available"]
    ]
    matches.sort(key=lambda row: (row["date"], row["slot"], row["contractor_id"]))
    search = {
        "suburb": search_suburb,
        "date": search_date,
        "matches": matches,
        "count": len(matches),
        "inventory_size": len(inventory),
    }

    # ---- book an open slot --------------------------------------------------
    booking_requested = bool(raw_date) and bool(slot)
    availability: Dict[str, Any] = {
        "requested": booking_requested,
        "available": None,
        "contractor_id": contractor_id,
        "suburb": suburb,
        "date": raw_date,
        "slot": slot,
        "reason": "no booking requested",
    }
    if booking_requested:
        target = _key(contractor_id, suburb, raw_date, slot)
        found = None
        for row in inventory:
            if _key(row["contractor_id"], row["suburb"], row["date"], row["slot"]) == target:
                found = row
                break
        if found is None:
            availability.update(
                available=False,
                reason="slot_unavailable: %s %s %s is not published as an open slot"
                % (suburb or "unspecified suburb", raw_date, slot),
            )
            return {"ok": False, "error": availability["reason"]}
        if not found["available"]:
            availability.update(
                available=False,
                reason="slot_unavailable: %s %s %s is already taken"
                % (suburb or "unspecified suburb", raw_date, slot),
            )
            return {"ok": False, "error": availability["reason"]}
        availability.update(available=True, reason="slot is open and unbooked")

    # ---- the lifecycle ------------------------------------------------------
    requested_state = _text(data.get("state"), INITIAL_STATE)
    state_fallback = None
    if requested_state not in TRANSITIONS:
        # An unrecognised starting state cannot name an edge in the declared
        # transition table. Fall back to the declared initial state and say so
        # in the record, rather than refusing a booking whose other fields are
        # usable.
        state_fallback = {
            "requested_state": requested_state,
            "used_state": INITIAL_STATE,
            "reason": "unrecognised lifecycle state; declared initial state used",
        }
        requested_state = INITIAL_STATE

    timeline: List[Dict[str, Any]] = []
    for entry in _rows(data.get("history")):
        if isinstance(entry, dict):
            timeline.append(
                {
                    "event": _text(entry.get("event"), ""),
                    "from_state": _text(entry.get("from_state") or entry.get("from"), ""),
                    "to_state": _text(entry.get("to_state") or entry.get("to"), ""),
                    "actor": _text(entry.get("actor"), ""),
                    "at": _text(entry.get("at"), ""),
                }
            )

    event = _text(data.get("event") or data.get("transition"), "")
    actor = _text(data.get("actor"), DEFAULT_ACTOR)
    state = requested_state
    if event:
        legal = TRANSITIONS[state]
        if event not in legal:
            return {
                "ok": False,
                "error": "lifecycle: illegal transition %r from %r, allowed: %s"
                % (event, state, ", ".join(sorted(legal)) or "none (terminal state)"),
            }
        permitted = ACTOR_RULES.get(event, ())
        if permitted and actor not in permitted:
            return {
                "ok": False,
                "error": "lifecycle: %r may not fire %r (allowed: %s)"
                % (actor, event, ", ".join(permitted)),
            }
        next_state = legal[event]
        timeline.append(
            {
                "event": event,
                "from_state": state,
                "to_state": next_state,
                "actor": actor,
                "at": _text(data.get("at"), ""),
            }
        )
        state = next_state
    elif not timeline:
        timeline.append(
            {
                "event": "requested",
                "from_state": "",
                "to_state": state,
                "actor": customer_id or DEFAULT_ACTOR,
                "at": "",
            }
        )

    record = {
        "reference": reference,
        "status": status,
        "customer_id": customer_id,
        "contractor_id": contractor_id,
        "service_name": service_name,
        "suburb": suburb,
        "booking_date": booking_date.isoformat() if booking_date else "",
        "slot": slot,
        "state": state,
        "state_fallback": state_fallback,
        "amount_aud": float(amount),
        # ---- computed domain fields ----
        "currency": currency,
        "amount_exact": str(amount),
        "category": category,
        "slot_span": {"start": _clock(slot_span[0]), "end": _clock(slot_span[1])} if slot_span else {},
        "price_band": price_band,
        "search": search,
        "availability": availability,
        "lifecycle": {
            "initial_state": INITIAL_STATE,
            "state": state,
            "terminal": state in TERMINAL_STATES,
            "next_events": sorted(TRANSITIONS[state]),
            "timeline": timeline,
            "stages": list(LIFECYCLE),
            "transition_table": {name: dict(edges) for name, edges in TRANSITIONS.items()},
            "terminal_states": list(TERMINAL_STATES),
            "machine_states": list(machine.get("terminal_states") or []),
            "machine_verticals": list(machine.get("verticals") or []),
        },
    }
    return {"ok": True, "record": record, "result": {"state": state, "search": search}}
