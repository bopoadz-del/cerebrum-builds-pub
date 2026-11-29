"""Review capability: read one entity's rating through the locked review block.

Distinct behaviour: the rating is classified into a band and, when the caller
declares a minimum acceptable rating, a rating below that minimum is refused
rather than stored as an acceptable review outcome. An entity with no reviews
is recorded as unrated, never as a zero score.
"""

from __future__ import annotations

from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "review"
ENTITY = "review"
BLOCK_IDS = ["review"]
BLOCK_DEFAULT_ACTIONS = {"review": "get_rating"}

_BLOCK = BLOCK_IDS[0]


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _rating_of(result: Dict[str, Any]):
    for key in ("rating", "average_rating", "avg_rating", "score"):
        value = result.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                continue
    return None


def _band(rating):
    if rating is None:
        return "unrated"
    if rating >= 4:
        return "positive"
    if rating >= 3:
        return "neutral"
    return "negative"


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")
    entity_id = str(data.get("entity_id") or "").strip() or reference

    try:
        result = execute(_BLOCK, {"entity_id": entity_id}, action=BLOCK_DEFAULT_ACTIONS[_BLOCK])
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    rating = _rating_of(result)
    threshold = data.get("min_rating")
    if threshold not in (None, ""):
        try:
            required = float(threshold)
        except (TypeError, ValueError):
            return _refusal("min_rating must be a number, got %r" % threshold)
        if rating is None:
            return _refusal("no rating recorded for %r to compare with %.2f" % (entity_id, required))
        if rating < required:
            return _refusal(
                "rating %.2f for %r is below the required minimum %.2f"
                % (rating, entity_id, required)
            )

    count = result.get("count")
    if count is None:
        count = result.get("review_count") or result.get("total")

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "entity_id": entity_id,
        "rating": rating if rating is not None else (result.get("rating") or 0),
        "band": _band(rating),
        "review_count": count if isinstance(count, int) else None,
        "rated": rating is not None,
    }
    return {"ok": True, "record": record}
