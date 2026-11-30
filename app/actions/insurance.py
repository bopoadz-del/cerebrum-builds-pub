"""Insurance capability — deterministic insurance-document analysis.

READS: insurance certificate / policy text from the caller.
WRITES: extracted entities, limits and deductibles from the insurance block.
NEVER: invents a coverage figure the text does not state.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "insurance"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["insurance"]
BLOCK_DEFAULT_ACTIONS = {"insurance": _DEFAULT_ACTIONS.get("insurance")}

DOCUMENT_TYPES = ("generic", "policy", "claim")


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    if empty_request(data):
        return success(
            {"reference": data.get("reference"), "status": data.get("status")},
            result={"processed": False, "note": "no input fields supplied"},
        )
    text = str(data.get("document_text") or "")
    if not text.strip():
        return refusal("document_text is required", field="document_text", reason="missing_required")
    document_type = str(data.get("document_type") or "generic").strip().lower()
    if document_type not in DOCUMENT_TYPES:
        return refusal("document_type is not declared", field="document_type", allowed=list(DOCUMENT_TYPES))

    ok, analysis = block_call(
        "insurance",
        {"text": text},
        params={"document_type": document_type},
    )
    if not ok:
        return refusal("insurance block refused the document: " + block_error(analysis), block="insurance")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "document_text": text,
        "document_type": document_type,
    }
    return success(
        record,
        result={
            "document_type": analysis.get("document_type") or document_type,
            "entities": analysis.get("entities"),
            "limits": analysis.get("limits"),
            "deductibles": analysis.get("deductibles"),
            "confidence": analysis.get("confidence"),
        },
    )
