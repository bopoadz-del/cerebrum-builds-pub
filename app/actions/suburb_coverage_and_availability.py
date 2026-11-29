"""Suburb coverage and availability capability.

A subcontractor declares the Queensland suburbs they serve, the days and
hours they work every week, and the dates they are away. The capability
answers the only question dispatch actually needs: is *this* suburb covered
on *this* date in *this* slot -- and if not, exactly which rule failed.

The bound ``dispatch_matching`` block (``register_worker``) carries the
worker identity and capacity into dispatch. Everything Queensland-specific
(the closed suburb list, recurring rosters, time off, the coverage decision,
the upcoming job list) is computed here.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "suburb_coverage_and_availability"
ENTITY = "suburb_coverage_and_availability"

BLOCK_IDS = ["dispatch_matching"]
BLOCK_DEFAULT_ACTIONS = {"dispatch_matching": "register_worker"}

#: The service area this platform trades in. A requested suburb outside this
#: list is not serviceable by anyone on the platform: it is refused, never
#: silently matched.
from app.suburbs import QUEENSLAND_SUBURBS, SUBURB_ALIASES

#: Everyday short forms a customer types instead of the gazetted name.

DAY_NAMES: Tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
_DAY_LOOKUP = {}
for _index, _name in enumerate(DAY_NAMES):
    _DAY_LOOKUP[_name.casefold()] = _index
    _DAY_LOOKUP[_name[:3].casefold()] = _index
_DAY_LOOKUP["tues"] = 1
_DAY_LOOKUP["thurs"] = 3

DEFAULT_WORKING_DAYS = "Mon,Tue,Wed,Thu,Fri"
DEFAULT_WORKING_HOURS = "08:00-17:00"
DEFAULT_REFERENCE = "record"
DEFAULT_STATUS = "open"
DEFAULT_SKILLS = ("general",)

_TIME_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$")
_DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DATE_AU_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


# --------------------------------------------------------------------- helpers
def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _canonical_suburb(value: Any) -> Optional[str]:
    label = " ".join(_text(value).split())
    if not label:
        return None
    key = label.casefold()
    for name in QUEENSLAND_SUBURBS:
        if name.casefold() == key:
            return name
    alias = SUBURB_ALIASES.get(key)
    if alias:
        return alias
    return None


def _suburb_list(value: Any) -> List[str]:
    if value is None:
        return []
    items = [str(item) for item in value] if isinstance(value, (list, tuple, set)) else [str(value)]
    out: List[str] = []
    for chunk in items:
        for piece in chunk.replace("\n", ",").replace(";", ",").replace("|", ",").split(","):
            label = piece.strip()
            if label and label not in out:
                out.append(label)
    return out


def _parse_time(token: str) -> Optional[int]:
    """Minutes since midnight for '7', '07:30', '3:30pm', '15:00'."""
    match = _TIME_RE.match(_text(token).replace(" ", "").lower())
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if meridiem:
        if hour == 12:
            hour = 0
        if meridiem == "pm":
            hour += 12
    if hour > 24 or minute > 59:
        return None
    if hour * 60 + minute > 24 * 60:
        return None
    return hour * 60 + minute


def _format_time(minutes: int) -> str:
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _parse_days(value: Any) -> List[int]:
    """Recurring working days from 'Mon-Fri', 'Monday to Friday', 'Mon,Wed'."""
    text = _text(value, DEFAULT_WORKING_DAYS)
    days: List[int] = []
    for chunk in text.replace(";", ",").replace("|", ",").replace("/", ",").split(","):
        token = chunk.strip().casefold()
        if not token:
            continue
        if token in ("weekdays", "weekday", "business days"):
            days.extend(range(0, 5))
            continue
        if token in ("weekends", "weekend"):
            days.extend([5, 6])
            continue
        parts = re.split(r"\s*(?:-|–|to|through|thru)\s*", token)
        if len(parts) == 2:
            start = _DAY_LOOKUP.get(parts[0].strip())
            end = _DAY_LOOKUP.get(parts[1].strip())
            if start is None or end is None:
                raise ValueError("working_days: unknown day %r" % chunk.strip())
            if start <= end:
                days.extend(range(start, end + 1))
            else:  # a roster that wraps the week, e.g. Sat-Mon
                days.extend(range(start, 7))
                days.extend(range(0, end + 1))
            continue
        single = _DAY_LOOKUP.get(token)
        if single is None:
            raise ValueError("working_days: unknown day %r" % chunk.strip())
        days.append(single)
    if not days:
        raise ValueError("working_days: no working day declared")
    ordered: List[int] = []
    for day in days:
        if day not in ordered:
            ordered.append(day)
    return sorted(ordered)


def _parse_windows(value: Any) -> List[Tuple[int, int]]:
    """Recurring working hours, possibly several windows per day."""
    text = _text(value, DEFAULT_WORKING_HOURS)
    windows: List[Tuple[int, int]] = []
    for chunk in text.replace(";", ",").replace("|", ",").split(","):
        token = chunk.strip()
        if not token:
            continue
        bounds = re.split(r"\s*(?:-|–|to)\s*", token)
        if len(bounds) != 2:
            raise ValueError("working_hours: expected 'HH:MM-HH:MM', got %r" % token)
        start = _parse_time(bounds[0])
        end = _parse_time(bounds[1])
        if start is None or end is None:
            raise ValueError("working_hours: bad time in %r" % token)
        if end <= start:
            raise ValueError("working_hours: window ends before it starts (%r)" % token)
        windows.append((start, end))
    if not windows:
        raise ValueError("working_hours: no working window declared")
    return sorted(windows)


def _parse_date(value: Any, field: str) -> date:
    text = _text(value)
    iso = _DATE_ISO_RE.match(text)
    if iso:
        return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
    au = _DATE_AU_RE.match(text)
    if au:
        return date(int(au.group(3)), int(au.group(2)), int(au.group(1)))
    raise ValueError("%s: expected a YYYY-MM-DD date, got %r" % (field, value))


def _int(value: Any, field: str) -> int:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("%s: must be a whole number, got %r" % (field, value))
    if number != number.to_integral_value():
        raise ValueError("%s: must be a whole number, got %r" % (field, value))
    return int(number)


def _parse_time_off(value: Any) -> List[date]:
    """Declared leave: single dates or 'start..end' ranges."""
    text = _text(value)
    if not text:
        return []
    days: List[date] = []
    for chunk in text.replace("\n", ",").replace(";", ",").replace("|", ",").split(","):
        token = chunk.strip()
        if not token:
            continue
        bounds = re.split(r"\s*(?:\.\.|–|to)\s*", token)
        start = _parse_date(bounds[0], "time_off")
        end = _parse_date(bounds[-1], "time_off")
        if end < start:
            raise ValueError("time_off: range ends before it starts (%r)" % token)
        cursor = start
        while cursor <= end:
            if cursor not in days:
                days.append(cursor)
            cursor = date.fromordinal(cursor.toordinal() + 1)
    return sorted(days)


def _parse_jobs(value: Any) -> List[Dict[str, Any]]:
    """Upcoming job rows from either a list of objects or 'date|suburb|slot|ref'."""
    rows: List[Dict[str, Any]] = []
    if value in (None, ""):
        return rows
    if isinstance(value, (list, tuple)):
        entries = list(value)
    else:
        entries = [chunk for chunk in str(value).replace("\n", ";").split(";") if chunk.strip()]
    for entry in entries:
        if isinstance(entry, dict):
            rows.append(
                {
                    "reference": _text(entry.get("reference") or entry.get("job_id"), ""),
                    "suburb": _text(entry.get("suburb"), ""),
                    "date": _text(entry.get("date") or entry.get("booking_date"), ""),
                    "slot": _text(entry.get("slot"), ""),
                }
            )
            continue
        pieces = [piece.strip() for piece in str(entry).split("|")]
        if len(pieces) < 2:
            continue
        rows.append(
            {
                "reference": pieces[3] if len(pieces) > 3 else "",
                "suburb": pieces[1],
                "date": pieces[0],
                "slot": pieces[2] if len(pieces) > 2 else "",
            }
        )
    return rows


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


# ------------------------------------------------------------------- coverage
def _coverage_decision(
    requested: str,
    requested_date: Optional[date],
    slot: str,
    areas: List[str],
    days: List[int],
    windows: List[Tuple[int, int]],
    leave: List[date],
) -> Dict[str, Any]:
    reasons: List[str] = []
    served = requested in areas
    if not served:
        reasons.append("suburb_not_served: %s is outside the declared service areas" % requested)

    day_ok: Optional[bool] = None
    hours_ok: Optional[bool] = None
    slot_start: Optional[int] = None
    slot_end: Optional[int] = None

    if requested_date is not None:
        weekday = requested_date.weekday()
        day_ok = weekday in days
        if not day_ok:
            reasons.append(
                "not_a_working_day: %s is a %s" % (requested_date.isoformat(), DAY_NAMES[weekday])
            )
        if requested_date in leave:
            reasons.append("time_off: %s is declared leave" % requested_date.isoformat())

    if slot:
        raw = _text(slot)
        bounds = re.split(r"\s*(?:-|–|to)\s*", raw)
        slot_start = _parse_time(bounds[0])
        slot_end = _parse_time(bounds[-1]) if len(bounds) > 1 else slot_start
        if slot_start is None or slot_end is None:
            raise ValueError("slot: expected 'HH:MM' or 'HH:MM-HH:MM', got %r" % slot)
        hours_ok = any(start <= slot_start and slot_end <= end for start, end in windows)
        if not hours_ok:
            reasons.append(
                "outside_working_hours: %s-%s is not inside any working window"
                % (_format_time(slot_start), _format_time(slot_end))
            )

    covered = served and (day_ok is not False) and (hours_ok is not False) and not any(
        reason.startswith("time_off:") for reason in reasons
    )

    return {
        "assessed": True,
        "suburb": requested,
        "date": requested_date.isoformat() if requested_date else "",
        "slot": _text(slot),
        "covered": covered,
        "suburb_served": served,
        "working_day_matched": day_ok,
        "within_working_hours": hours_ok,
        "slot_start": _format_time(slot_start) if slot_start is not None else "",
        "slot_end": _format_time(slot_end) if slot_end is not None else "",
        "reasons": reasons,
    }


# --------------------------------------------------------------------- handler
def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})

    reference = _text(data.get("reference"), DEFAULT_REFERENCE)
    status = _text(data.get("status"), DEFAULT_STATUS)
    contractor_id = _text(data.get("contractor_id"), reference)
    name = _text(data.get("name") or data.get("business_name"), "Contractor")

    # ---- suburbs: every declared and requested suburb must be a real one ---
    declared_raw = _suburb_list(data.get("suburbs") or data.get("active_suburbs"))
    requested_raw = _suburb_list(data.get("requested_suburb") or data.get("search_suburb"))

    unknown: List[str] = []
    areas: List[str] = []
    for label in declared_raw:
        canonical = _canonical_suburb(label)
        if canonical is None:
            unknown.append(label)
        elif canonical not in areas:
            areas.append(canonical)

    requested = ""
    for label in requested_raw:
        canonical = _canonical_suburb(label)
        if canonical is None:
            unknown.append(label)
        elif not requested:
            requested = canonical

    if unknown:
        return {
            "ok": False,
            "error": "suburbs: not a Queensland suburb in this service area: %s"
            % ", ".join(sorted(set(unknown))),
        }

    # ---- roster ------------------------------------------------------------
    try:
        days = _parse_days(data.get("working_days"))
        windows = _parse_windows(data.get("working_hours"))
        leave = _parse_time_off(data.get("time_off"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    # ---- capacity ----------------------------------------------------------
    raw_capacity = data.get("capacity")
    try:
        capacity = _int(raw_capacity, "capacity") if raw_capacity not in (None, "") else 1
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if capacity < 1:
        return {"ok": False, "error": "capacity: must be at least 1, got %d" % capacity}

    skills = _suburb_list(data.get("skills")) or list(DEFAULT_SKILLS)

    # ---- bound block: worker identity and capacity -------------------------
    block = _call(
        "dispatch_matching",
        {
            "worker_id": contractor_id,
            "name": name,
            "skills": list(skills),
            "suburbs": list(areas),
            "capacity": capacity,
            "location": {"suburbs": list(areas)},
        },
        "register_worker",
    )
    if block["failed"]:
        return {"ok": False, "error": block["error"]}
    worker = block["result"]
    worker_id = _text(worker.get("worker_id"), contractor_id)

    # ---- coverage decision -------------------------------------------------
    requested_date: Optional[date] = None
    raw_date = _text(data.get("booking_date") or data.get("date"))
    if raw_date:
        try:
            requested_date = _parse_date(raw_date, "booking_date")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    slot = _text(data.get("slot"))

    if requested:
        try:
            decision = _coverage_decision(requested, requested_date, slot, areas, days, windows, leave)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    else:
        decision = {
            "assessed": False,
            "suburb": "",
            "date": "",
            "slot": slot,
            "covered": None,
            "suburb_served": None,
            "working_day_matched": None,
            "within_working_hours": None,
            "slot_start": "",
            "slot_end": "",
            "reasons": ["no coverage request supplied (requested_suburb missing)"],
        }

    # ---- upcoming jobs -----------------------------------------------------
    as_of_raw = _text(data.get("as_of"))
    try:
        as_of = _parse_date(as_of_raw, "as_of") if as_of_raw else date.today()
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    upcoming: List[Dict[str, Any]] = []
    for row in _parse_jobs(data.get("upcoming_jobs")):
        try:
            job_date = _parse_date(row["date"], "upcoming_jobs") if row["date"] else as_of
        except ValueError:
            continue
        if job_date < as_of:
            continue
        upcoming.append({**row, "date": job_date.isoformat()})
    upcoming.sort(key=lambda job: (job["date"], job["slot"], job["reference"]))
    upcoming_summary = "; ".join(
        "%s %s %s%s"
        % (
            job["date"],
            job["slot"] or "--:--",
            job["suburb"] or "unspecified",
            " (%s)" % job["reference"] if job["reference"] else "",
        )
        for job in upcoming
    )

    record = {
        "reference": reference,
        "status": status,
        "contractor_id": contractor_id,
        "suburbs": ", ".join(areas),
        "working_days": ",".join(DAY_NAMES[day][:3] for day in days),
        "working_hours": ",".join("%s-%s" % (_format_time(s), _format_time(e)) for s, e in windows),
        "time_off": ",".join(day.isoformat() for day in leave),
        "upcoming_jobs": upcoming_summary,
        # ---- computed domain fields ----
        "worker_id": worker_id,
        "service_areas": list(areas),
        "service_area_count": len(areas),
        "working_day_names": [DAY_NAMES[day] for day in days],
        "availability_windows": [
            {"start": _format_time(start), "end": _format_time(end)} for start, end in windows
        ],
        "time_off_dates": [day.isoformat() for day in leave],
        "capacity": capacity,
        "skills": list(skills),
        "as_of": as_of.isoformat(),
        "coverage": decision,
        "covered": decision["covered"],
        "upcoming_job_count": len(upcoming),
        "upcoming_jobs_detail": upcoming,
        "service_area_catalogue": list(QUEENSLAND_SUBURBS),
        "dispatch": {
            "block": "dispatch_matching",
            "action": BLOCK_DEFAULT_ACTIONS["dispatch_matching"],
            "worker_id": worker_id,
            "capacity": int(worker.get("capacity") or capacity),
        },
    }
    return {"ok": True, "record": record, "result": {"coverage": decision}}
