"""Contractor availability and schedule.

READS: the contractor's own working window (weekday, start, end, capacity).
WRITES: the availability decision in the response; no external block.
NEVER: invents a window the contractor did not state.
"""

from __future__ import annotations

from datetime import time
from typing import Any, Dict, Optional

from app.actions._support import empty_request, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "contractor_availability_and_schedule"
ENTITY = CAPABILITY_ID
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _clock(value: Any) -> Optional[time]:
    text = str(value or "").strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        second = int(parts[2]) if len(parts) > 2 else 0
    except (TypeError, ValueError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return time(hour, minute, second)


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    contractor_id = str(data.get("contractor_id") or data.get("reference") or "").strip()
    if not contractor_id:
        return refusal("contractor_id is required", field="contractor_id", reason="missing_required")
    weekday = str(data.get("weekday") or "").strip()
    if weekday not in WEEKDAYS:
        return refusal("weekday must be a named day", field="weekday", allowed=WEEKDAYS, reason="not_allowed")

    start = _clock(data.get("start_time"))
    end = _clock(data.get("end_time"))
    if (data.get("start_time") or data.get("end_time")) and (start is None or end is None):
        return refusal("start_time and end_time must be HH:MM[:SS]", field="start_time")
    if start is not None and end is not None and end < start:
        return refusal("end_time cannot be before start_time", field="end_time", reason="out_of_range")

    try:
        capacity = float(data.get("capacity") or 1.0)
    except (TypeError, ValueError):
        return refusal("capacity must be a number", field="capacity")
    if capacity < 0:
        return refusal("capacity cannot be negative", field="capacity", reason="out_of_range")

    available = bool(data.get("available", True))
    window = {
        "weekday": weekday,
        "start_time": start.strftime("%H:%M:%S") if start else None,
        "end_time": end.strftime("%H:%M:%S") if end else None,
        "capacity": capacity,
    }
    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "contractor_id": contractor_id,
        "weekday": weekday,
        "start_time": window["start_time"],
        "end_time": window["end_time"],
        "capacity": capacity,
        "available": available,
        "window": window,
        "day_off": not available,
    }
    spans_time = bool(start is not None and end is not None and end > start)
    return success(
        record,
        result={"availability": window, "bookable": available and capacity > 0 and spans_time},
    )
