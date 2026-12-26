"""Adapter to the readiness_engine block for inspection hold points.

A required hold point passes only when its acceptance criterion is quoted; UNKNOWN is unclear and never passes.
"""
from __future__ import annotations

from typing import Any, Iterable

from factory_stamped.store_blocks import run

from .errors import unprocessable

POINT_TYPES = ("hold", "witness", "review")


def _quoted(criterion: Any) -> bool:
    if not isinstance(criterion, str):
        return False
    word = criterion.strip()
    return bool(word) and word.upper() not in ("UNKNOWN", "NOT GIVEN", "NONE", "N/A")


def normalize_points(points: Any) -> list[dict[str, str]]:
    if not isinstance(points, list) or not points:
        raise unprocessable("points must be a non-empty list of inspection points", "points")
    out = []
    for i, point in enumerate(points):
        if not isinstance(point, dict):
            raise unprocessable(f"points[{i}] must be an object", "points")
        desc = point.get("description")
        if not isinstance(desc, str) or not desc.strip():
            raise unprocessable(f"points[{i}].description is required", "points")
        ptype = str(point.get("point_type") or "").strip().lower()
        if ptype not in POINT_TYPES:
            raise unprocessable(f"points[{i}].point_type must be one of: {', '.join(POINT_TYPES)}", "points")
        criterion = point.get("criterion")
        if _quoted(criterion):
            criterion = str(criterion).strip()
        else:
            criterion = "UNKNOWN"
        out.append({"description": desc.strip(), "point_type": ptype, "criterion": criterion})
    return out


def evaluate_hold_points(points: Iterable[dict[str, Any]]) -> dict[str, Any]:
    holds = [p for p in points if p.get("point_type") == "hold"]
    if not holds:
        return {"ready": True, "checked": 0, "unmet": [], "unclear": [], "optional_not_met": [], "engine": "readiness_engine"}
    checklist = []
    state = {}
    for i, p in enumerate(holds):
        item = f"hold_{i + 1}"
        checklist.append({"id": item, "required": True})
        state[item] = "yes" if _quoted(p.get("criterion")) else "UNKNOWN"
    try:
        result = run("readiness_engine", input={"action": "evaluate", "checklist": checklist, "state": state})
        return {
            "ready": bool(result.get("ready")),
            "checked": result.get("checked", len(holds)),
            "unmet": result.get("unmet", []),
            "unclear": result.get("unclear", []),
            "optional_not_met": result.get("optional_not_met", []),
            "engine": "readiness_engine",
        }
    except RuntimeError as exc:
        return {"ready": False, "checked": len(holds), "unmet": [], "unclear": [{"error": str(exc)}],
                "optional_not_met": [], "engine": "readiness_engine"}


def criteria_ready(points: Iterable[dict[str, Any]]) -> bool:
    return bool(evaluate_hold_points(points).get("ready"))
