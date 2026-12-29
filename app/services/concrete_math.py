"""General concrete arithmetic built into the product: shown as the product's own calculation, not a record."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

_DATE_FORMS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %B %Y", "%B %d %Y", "%d %b %Y", "%b %d %Y")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def volume_rectangular(length_m: Decimal, width_m: Decimal, height_m: Decimal) -> Decimal:
    return _q3(length_m * width_m * height_m)


def volume_cylindrical(diameter_m: Decimal, height_m: Decimal) -> Decimal:
    radius = diameter_m / 2
    return _q3(Decimal(str(math.pi)) * radius * radius * height_m)


def cylinder_strength(load_kn: Decimal, diameter_mm: Decimal) -> Decimal:
    """Load in kN over the nominal cross-section in mm2 gives MPa (N/mm2)."""
    radius = diameter_mm / 2
    area = Decimal(str(math.pi)) * radius * radius
    return _q2(load_kn * Decimal("1000") / area)


def parse_any_date(text: str) -> date | None:
    cleaned = text.strip()
    for form in _DATE_FORMS:
        try:
            return datetime.strptime(cleaned, form).date()
        except ValueError:
            continue
    return None


def days_between_dates(start: date, end: date) -> int:
    return (end - start).days


def _to_metres(value: float, unit: str | None) -> Decimal:
    unit = (unit or "m").lower()
    factor = {"m": Decimal("1"), "cm": Decimal("0.01"), "mm": Decimal("0.001"), "ft": Decimal("0.3048")}.get(unit, Decimal("1"))
    return Decimal(str(value)) * factor


def _to_mm(value: float, unit: str | None) -> Decimal:
    unit = (unit or "mm").lower()
    factor = {"mm": Decimal("1"), "cm": Decimal("10"), "m": Decimal("1000")}.get(unit, Decimal("1"))
    return Decimal(str(value)) * factor


def try_calculation(question: str) -> dict[str, Any] | None:
    """Recognise a general concrete arithmetic question and work it out."""
    q = question.strip()
    low = q.lower()

    # Days between two stated dates
    if "days between" in low or ("how many days" in low and "between" in low):
        dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b|\b\d{1,2}\s+[A-Za-z]+\s+\d{4}\b|\b[A-Za-z]+\s+\d{1,2},?\s+\d{4}\b", q)
        parsed = [parse_any_date(d) for d in dates[:2]]
        if len(parsed) == 2 and all(parsed):
            start, end = parsed
            days = days_between_dates(start, end)
            return {
                "type": "days_between",
                "inputs": {"start_date": start.isoformat(), "end_date": end.isoformat()},
                "result": days,
                "unit": "days",
                "formula": "(end date - start date) in days",
                "label": "Product calculation, not a record",
            }

    # Cylinder strength from load and diameter
    if ("strength" in low or "mpa" in low) and ("load" in low or "kn" in low) and "diameter" in low:
        load_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(kn|n)\b", low)
        dia_match = re.search(r"diameter[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m)?", low)
        if load_match and dia_match:
            load_value = float(load_match.group(1))
            if load_match.group(2) == "n":
                load_value = load_value / 1000.0
            diameter_mm = _to_mm(float(dia_match.group(1)), dia_match.group(2))
            strength = cylinder_strength(Decimal(str(load_value)), diameter_mm)
            return {
                "type": "cylinder_strength",
                "inputs": {"load_kn": load_value, "diameter_mm": float(diameter_mm)},
                "result": float(strength),
                "unit": "MPa",
                "formula": "load (kN) x 1000 / (pi x (diameter / 2)^2)",
                "label": "Product calculation, not a record",
            }

    # Volume of a stated shape
    if "volume" in low:
        without_dates = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b", " ", low)
        numbers = re.findall(r"([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m|ft)?\b", without_dates)
        cleaned = [(float(n), u or None) for n, u in numbers]
        if any(word in low for word in ("cylinder", "round", "circular", "column")):
            # look for diameter and height (two measures; diameter may be stated directly)
            dia_match = re.search(r"diameter[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m|ft)?", low)
            height_match = re.search(r"(?:height|deep|depth|long)[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m|ft)?", low)
            if dia_match and height_match:
                d = _to_metres(float(dia_match.group(1)), dia_match.group(2))
                h = _to_metres(float(height_match.group(1)), height_match.group(2))
                result = volume_cylindrical(d, h)
                return {
                    "type": "volume_cylinder",
                    "inputs": {"diameter_m": float(d), "height_m": float(h)},
                    "result": float(result),
                    "unit": "m3",
                    "formula": "pi x (diameter / 2)^2 x height",
                    "label": "Product calculation, not a record",
                }
            if len(cleaned) >= 2:
                d = _to_metres(cleaned[0][0], cleaned[0][1])
                h = _to_metres(cleaned[1][0], cleaned[1][1])
                result = volume_cylindrical(d, h)
                return {
                    "type": "volume_cylinder",
                    "inputs": {"diameter_m": float(d), "height_m": float(h)},
                    "result": float(result),
                    "unit": "m3",
                    "formula": "pi x (diameter / 2)^2 x height",
                    "label": "Product calculation, not a record",
                }
        if len(cleaned) >= 3 and any(word in low for word in ("rectangular", "slab", "footing", "wall", "beam", "box", "pad", "block", "prism")):
            dims = cleaned[:3]
            l = _to_metres(dims[0][0], dims[0][1])
            w = _to_metres(dims[1][0], dims[1][1])
            h = _to_metres(dims[2][0], dims[2][1])
            result = volume_rectangular(l, w, h)
            return {
                "type": "volume_rectangular",
                "inputs": {"length_m": float(l), "width_m": float(w), "height_m": float(h)},
                "result": float(result),
                "unit": "m3",
                "formula": "length x width x height",
                "label": "Product calculation, not a record",
            }
    return None
