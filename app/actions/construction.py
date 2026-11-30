"""Construction capability — deterministic analysis of delivery-job documents.

READS: the document text and the requested analysis type.
WRITES: the construction block's structured analysis.
NEVER: invents measurements the text does not contain.
"""

from __future__ import annotations

from typing import Any, Dict

from app.actions._support import empty_request, block_call, block_error, refusal, success
from app.dispatch import BLOCK_DEFAULT_ACTIONS as _DEFAULT_ACTIONS

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "construction"
ENTITY = CAPABILITY_ID
BLOCK_IDS = ["construction"]
BLOCK_DEFAULT_ACTIONS = {"construction": _DEFAULT_ACTIONS.get("construction")}

ANALYSIS_TYPES = ("generic", "drawing", "specification", "contract", "schedule")


def _summary(result: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("measurements", "quantities", "materials", "metadata", "confidence")
    return {key: result.get(key) for key in keys if key in result}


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
    analysis_type = str(data.get("analysis_type") or "generic").strip().lower()
    if analysis_type not in ANALYSIS_TYPES:
        return refusal("analysis_type is not declared", field="analysis_type", allowed=list(ANALYSIS_TYPES))

    ok, analysis = block_call(
        "construction",
        {"text": text},
        params={"analysis_type": analysis_type},
    )
    if not ok:
        return refusal("construction block refused the document: " + block_error(analysis), block="construction")

    record = {
        "reference": data.get("reference"),
        "status": data.get("status"),
        "document_text": text,
        "analysis_type": analysis_type,
    }
    return success(record, result={"analysis": _summary(analysis), "analysis_type": analysis_type})
