"""rubric_grading: five 0-20 criterion scores -> total, band, program average.

The arithmetic is the kernel's own (total / band / weighted_average); the band
thresholds and weights come from the installed pack's rubric, never a literal.
"""

from __future__ import annotations

from typing import Any

from app.action_support import load_packs, parse_scores, pack_for
from app.formulas import program_average, rubric_band, rubric_total

CAPABILITY_ID = "rubric_grading"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# RUBRIC READS: the domain pack rubric (bands, criteria, weights) + kernel
#               rubric.total / band / weighted_average.
# WRITES: the caller's result. NEVER: a hardwired threshold or weight.


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    track = pack_for(str(body.get("track_id") or ""), load_packs())
    scores = parse_scores(body.get("scores"))
    try:
        total = rubric_total(scores)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    defenses = [
        item.strip().upper()
        for item in str(body.get("defense_results") or "").replace(";", ",").split(",")
        if item.strip()
    ]
    capstone = str(body.get("capstone_status") or "").strip().upper() or None
    average = program_average(
        [total] if total is not None else [],
        defenses,
        capstone,
        track.weights,
    )
    return {
        "ok": True,
        "result": {
            "track": track.id,
            "scores": scores,
            "total": total,
            "band": rubric_band(total, track.rubric) if total is not None else None,
            "bands": dict(track.rubric.bands),
            "criteria": [criterion.name for criterion in track.rubric.criteria],
            "defense_results": defenses,
            "capstone_status": capstone,
            "average": round(average, 4) if average is not None else None,
            "graduated": bool(
                average is not None
                and average >= track.rubric.bands["B"]
                and defenses
                and all(item == "PASS" for item in defenses)
                and capstone == "ACCEPT"
            ),
        },
    }
