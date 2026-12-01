"""Review records through the vendored review block."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "review"
BLOCK_IDS = ["review"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = domain.text(data.get("review_reference"), domain.text(data.get("reference")))
    answer = execute("review", {"block_id": reference}, action="get_reviews")
    if block_refused(answer):
        return {"ok": False, "error": "review block refused: %s" % answer.get("error")}
    result = {
        "review_reference": reference,
        "decision": domain.text(data.get("decision"), "pending"),
        "reviews": answer.get("reviews", []) if isinstance(answer, dict) else [],
        "count": answer.get("count", 0) if isinstance(answer, dict) else 0,
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
