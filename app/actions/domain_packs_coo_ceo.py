"""domain_packs_coo_ceo: what the installed executive-program packs contain.

Loads every pack through the kernel and checks the structural promises
(weeks sum to length_weeks, every week carries a deliverable of at least one
page). The content itself is data, never returned as a code literal.
"""

from __future__ import annotations

from typing import Any

from app.action_support import load_packs, pack_for, pack_summary

CAPABILITY_ID = "domain_packs_coo_ceo"
BLOCK_IDS: list[str] = []
AUTHORED_BY = "codewhale exec"

# PACKS READS: app/factory/standards/domain_packs/executive_programs/*.yaml.
# WRITES: the caller's result. NEVER: pack content transcribed into code.


def _check(track) -> dict[str, Any]:
    weeks = [week for term in track.terms for week in term.weeks]
    return {
        "id": track.id,
        "weeks": len(weeks),
        "weeks_match": len(weeks) == track.length_weeks,
        "every_week_has_deliverable": all(
            week.deliverable is not None and week.deliverable.pages >= 1 for week in weeks
        ),
        "weights_sum": track.weights.memos + track.weights.defenses + track.weights.capstone,
        "criteria": len(track.rubric.criteria),
    }


def handle(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    tracks = load_packs()
    selected = pack_for(str(body.get("pack_id") or ""), tracks)
    checks = [_check(track) for track in tracks]
    return {
        "ok": True,
        "result": {
            "packs": [pack_summary(track) for track in tracks],
            "selected": pack_summary(selected),
            "checks": checks,
            "verified": all(
                item["weeks_match"] and item["every_week_has_deliverable"] for item in checks
            ),
        },
    }
