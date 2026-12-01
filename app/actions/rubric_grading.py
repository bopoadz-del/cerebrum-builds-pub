"""rubric_grading — deterministic rubric totals, bands and graduation."""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import accept, first_track, refuse, requested, track_by_id
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "rubric_grading"
ENTITY = CAPABILITY_ID
BLOCK_IDS: list[str] = []


def _scores(raw: Any) -> list:
    """Criterion scores from the caller: no scores is *no scores*, not a
    canned pass. A present value that is not a number is a missing score."""
    if isinstance(raw, (list, tuple)):
        out = []
        for item in raw:
            try:
                out.append(int(item))
            except (TypeError, ValueError):
                out.append(None)
        return out
    return [None, None, None, None, None]


def _defenses(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(item).strip().upper() for item in raw]
    return []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = payload or {}
    try:
        from app.cerebrum_product_kernel.programs import band, graduated, total, weighted_average
    except Exception as exc:  # noqa: BLE001
        return refuse(CAPABILITY_ID, f"kernel unavailable: {exc}")

    wanted = str(payload.get("track_id") or "").strip()
    track = (track_by_id(wanted) if wanted else None) or first_track()
    if track is None:
        return refuse(CAPABILITY_ID, "no rubric pack installed")

    scores = _scores(payload.get("memo_scores"))
    try:
        memo_total = total(scores)
    except ValueError as exc:
        return refuse(CAPABILITY_ID, str(exc))
    letter = band(memo_total, track.rubric) if memo_total is not None else None

    defenses = _defenses(payload.get("defense_results"))
    capstone = payload.get("capstone_status")
    capstone = str(capstone).strip().upper() if capstone is not None else None
    average = weighted_average([memo_total], defenses, capstone, track.weights)
    passed = graduated(average, defenses, capstone, track.rubric)

    result: Dict[str, Any] = dict(requested(payload))
    result.update({
        "track": track.id,
        "scores": scores,
        "total": memo_total,
        "band": letter,
        "bands": track.rubric.bands,
        "average": average,
        "graduated": passed,
        "defenses": defenses,
        "capstone_status": capstone,
        "criteria": [criterion.name for criterion in track.rubric.criteria],
        "points_each": track.rubric.points_each,
    })
    return accept(CAPABILITY_ID, result)
