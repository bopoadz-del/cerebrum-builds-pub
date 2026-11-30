"""Email capability — validates addresses and sends via the email block.

READS: the operation, recipient, subject and body.
WRITES: the email block's validation or delivery result.
NEVER: reports a delivery that the provider did not accept.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "email"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["email"]
BLOCK_DEFAULT_ACTIONS = {"email": _DEFAULT_ACTIONS.get("email")}

OPERATIONS = ("validate_address", "send")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    operation = str(data.get("operation") or "validate_address").strip().lower()
    recipient = str(data.get("recipient") or "").strip()
    if operation not in OPERATIONS:
        return refusal("operation is not declared", field="operation", allowed=list(OPERATIONS))
    if not recipient:
        return refusal("recipient is required", field="recipient", reason="missing_required")

    if operation == "validate_address":
        ok, result = block_call("email", {"email": recipient}, action="validate_address")
        if not ok:
            return refusal("email block refused the address: " + block_error(result), block="email")
        if result.get("error"):
            return refusal("email block refused the address: " + str(result.get("error")), block="email")
        record = {
            "reference": data.get("reference"),
            "status": data.get("status"),
            "operation": operation,
            "recipient": recipient,
            "subject": data.get("subject"),
            "body": data.get("body"),
        }
        return success(record, result={"valid": result.get("valid"), "normalized": result.get("normalized")})

    ok, result = block_call(
        "email",
        {
            "to": recipient,
            "subject": data.get("subject") or "Delivery Service Platform",
            "body": data.get("body") or "",
        },
        action="send",
    )
    if not ok:
        return refusal("email delivery failed: " + block_error(result), block="email")
    if result.get("error"):
        return refusal("email delivery failed: " + str(result.get("error")), block="email")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "operation": operation,
        "recipient": recipient,
        "subject": data.get("subject"),
        "body": data.get("body"),
    }
    return success(record, result={"delivery": result})
