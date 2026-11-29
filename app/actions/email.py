"""Email capability: validate one recipient address through the locked block.

Distinct behaviour: the address is refused here when it is malformed and again
when the block's own validator disagrees, so a bad recipient can never be
stored as a validated one. Only the block's ``validate_address`` action is
used - nothing is sent.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "email"
ENTITY = "email"
BLOCK_IDS = ["email"]
BLOCK_DEFAULT_ACTIONS = {"email": "validate_address"}

_BLOCK = BLOCK_IDS[0]
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_DEFAULT_ADDRESS = "guest@example.com"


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


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    if "to" in data and not str(data.get("to") or "").strip():
        return _refusal("to is empty; a recipient is required")
    address = str(data.get("to") or "").strip() or _DEFAULT_ADDRESS

    if not _ADDRESS.match(address):
        return _refusal("invalid recipient address %r" % address)

    subject = str(data.get("subject") or "Record %s update" % reference)
    body = str(data.get("body") or "Status update for %s." % reference)

    try:
        result = execute(
            _BLOCK,
            {"email": address, "to": address, "subject": subject, "body": body},
            action=BLOCK_DEFAULT_ACTIONS[_BLOCK],
        )
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    if result.get("valid") is not True:
        return _refusal("the address validator rejected %r" % address)

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "to": str(result.get("normalized") or address),
        "subject": subject,
        "body": body,
        "address_valid": True,
        "domain": address.rsplit("@", 1)[-1].lower(),
        "sent": False,
    }
    return {"ok": True, "record": record}
