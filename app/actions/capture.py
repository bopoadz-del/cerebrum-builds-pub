"""Capture: free-text enquiry captured into structured tags and entities.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  invented entities the text does not contain
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "capture"
ENTITY = "capture"
BLOCK_IDS = ["capture"]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    raw_text = str(data.get("raw_text") or "")
    if not raw_text.strip():
        return {"ok": True, "record": {"raw_text": raw_text,
                                       "source": data.get("source"),
                                       "tags": data.get("tags")},
                "entities": {}, "awaiting_input": True}
    captured = execute(
        "capture",
        {"raw_text": raw_text, "source": data.get("source") or "enquiry"},
    )
    if not ok(captured):
        return {"ok": False, "error": refusal(captured), "block": "capture"}
    tags = captured.get("tags") or []
    record = {
        "raw_text": raw_text,
        "source": data.get("source"),
        "tags": ",".join(str(tag) for tag in tags) if tags else data.get("tags"),
    }
    return {"ok": True, "record": record, "entities": captured.get("entities") or {}}
