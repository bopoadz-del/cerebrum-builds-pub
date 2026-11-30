"""Customer non-release blocking at the sign-off step.

READS: whether the customer refuses to release funds and the reason code
       they give.
WRITES: the blocking decision (blocked / cleared) with the rule that fired.
NEVER: blocks a customer who gave a valid reason, and never clears a
       refusal that names no valid reason.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "customer_non_release_blocking"
ENTITY = CAPABILITY_ID
BLOCK_IDS = []
BLOCK_DEFAULT_ACTIONS = {}

VALID_REASON_CODES = (
    "work_not_completed",
    "work_not_as_described",
    "damage_not_repaired",
    "safety_concern",
)


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    customer_id = str(data.get("customer_id") or "").strip()
    job_id = str(data.get("job_id") or data.get("reference") or "").strip()
    if not customer_id:
        return refusal("customer_id is required", field="customer_id", reason="missing_required")
    if not job_id:
        return refusal("job_id is required", field="job_id", reason="missing_required")

    refused = bool(data.get("release_refused"))
    reason_code = str(data.get("reason_code") or "not_stated").strip()
    reason_text = str(data.get("reason") or "").strip()

    rule = None
    if not refused:
        blocking_status = "cleared"
        rule = "customer_released_funds"
    elif reason_code in VALID_REASON_CODES and reason_text:
        blocking_status = "cleared"
        rule = "valid_reason_supplied"
    else:
        blocking_status = "blocked"
        rule = "release_refused_without_valid_reason"

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "customer_id": customer_id,
        "job_id": job_id,
        "release_refused": refused,
        "reason_code": reason_code,
        "blocking_status": blocking_status,
        "reason": reason_text,
        "rule": rule,
    }
    return success(
        record,
        result={
            "blocking_status": blocking_status,
            "rule": rule,
            "valid_reason_codes": list(VALID_REASON_CODES),
            "audit_note": "blocking decision recorded for the audit trail",
        },
    )
