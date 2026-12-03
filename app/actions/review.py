"""Review capability (reused review block).

SCOPE
READS:  caller input; the review block's review contract.
WRITES: caller output only (the HTTP route persists the review record).
NEVER:  store writes from the handler, fabricated ratings.

This platform reviews its own certificates, not marketplace purchases, so the
block's purchase-verification gate is configured off for a certificate review:
there is no billing purchase for an interim certificate to verify against.
The block still validates the rating, moderates the text and answers with the
review it recorded.
"""

from __future__ import annotations

import json

from app.actions._support import block_failed, integer, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "review"
ENTITY = "review"
BLOCK_IDS = ["review"]
BLOCK_DEFAULT_ACTIONS = {"review": BLOCK_DEFAULT_ACTIONS.get("review")}

ACTIONS = (
    "get_reviews",
    "submit_review",
    "get_rating",
    "verify_purchase",
    "get_user_reviews",
)

# A certificate review is internal quality assurance; it is not a purchase
# of the block-store item the ReviewBlock was donated from.
REVIEW_CONFIG = {"require_verified": False, "auto_moderate": True}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("review_action") or "get_reviews")
    if action not in ACTIONS:
        return refuse("unknown review action: %s" % action)

    reference = text(payload.get("certificate_reference") or "certificate")
    reviewer = text(payload.get("reviewer") or "commercial-team")
    block_input = {
        "block_id": reference,
        "user_id": reviewer,
        "rating": integer(payload.get("rating")),
        "review_text": text(payload.get("review_text")),
    }
    result = execute(
        "review",
        block_input,
        action=action,
        params={"action": action},
        config=REVIEW_CONFIG,
    )
    failure = block_failed(result)
    if failure:
        return refuse("review block refused: %s" % failure)

    answer = result.get("result") if isinstance(result, dict) else {}
    review_id = ""
    submitted = False
    if isinstance(answer, dict):
        review_id = text(answer.get("review_id"))
        submitted = bool(answer.get("submitted"))

    record = {
        "id": payload.get("id"),
        "certificate_reference": reference,
        "reviewer": reviewer,
        "rating": integer(payload.get("rating"), 1),
        "review_text": text(payload.get("review_text")),
        "review_action": action,
        "review_id": review_id,
        "submitted": submitted,
        "reviews": json.dumps(answer, sort_keys=True, default=str),
        "authority_label": "layer 4: procedure",
    }
    return ok(record)
