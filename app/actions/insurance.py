"""Insurance capability: analyse an insurance document through the locked block.

Distinct behaviour: blank document text is refused (there is nothing to
analyse), and the handler records which declared coverage markers the text
actually names, so the stored analysis can be audited without re-reading the
document.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "insurance"
ENTITY = "insurance"
BLOCK_IDS = ["insurance"]
BLOCK_DEFAULT_ACTIONS = {"insurance": "analyse"}

_BLOCK = BLOCK_IDS[0]
_DEFAULT_TEXT = "certificate of currency public liability insurance"
_MARKERS = (
    ("certificate_of_currency", "certificate of currency"),
    ("public_liability", "public liability"),
    ("professional_indemnity", "professional indemnity"),
    ("workers_compensation", "workers compensation"),
    ("excess", "excess"),
    ("expiry", "expiry"),
    ("indemnity", "indemnity"),
)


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


def _markers(text: str) -> List[str]:
    lowered = text.lower()
    return [name for name, needle in _MARKERS if needle in lowered]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    supplied = data.get("document_text")
    if supplied is not None and not str(supplied).strip():
        return _refusal("document_text is empty; nothing to analyse")
    text = str(supplied).strip() if supplied is not None else _DEFAULT_TEXT
    document_type = str(data.get("document_type") or "")

    try:
        result = execute(_BLOCK, {"text": text, "document_type": document_type})
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    analysis = result.get("analysis")
    if analysis is None:
        analysis = {
            key: value
            for key, value in result.items()
            if key not in ("status", "ok", "text", "document_text")
            and isinstance(value, (str, int, float, bool, list, dict))
        }
    markers = _markers(text)

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "document_text": text,
        "document_type": str(result.get("document_type") or document_type),
        "analysis": json.dumps(analysis, sort_keys=True, default=str),
        "coverage_markers": json.dumps(markers),
        "marker_count": len(markers),
        "character_count": len(text),
    }
    return {"ok": True, "record": record}
