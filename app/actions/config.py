"""Config capability: read one declared setting from the locked config block.

Distinct behaviour: an empty key is refused (a setting cannot be addressed by
a blank name), and the record states plainly whether the block actually held a
value for that key instead of storing an empty read as if it were configured.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "config"
ENTITY = "config"
BLOCK_IDS = ["config"]
BLOCK_DEFAULT_ACTIONS = {"config": "get"}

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


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    if "key" in data and not str(data.get("key") or "").strip():
        return _refusal("key is empty; a setting must be named")
    key = str(data.get("key") or "setting").strip()
    block = str(data.get("block") or "platform").strip() or "platform"

    try:
        result = execute(_BLOCK, {"block": block, "key": key}, action=BLOCK_DEFAULT_ACTIONS[_BLOCK])
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    fetched = result if isinstance(result, dict) else {}
    # The block answers with the settings map for the named block; a scalar
    # lookup by key (or by the declared "value" field) is what gets stored.
    if key in fetched:
        raw_value = fetched.get(key)
    else:
        raw_value = fetched.get("value")
    found = raw_value is not None
    stored = "" if raw_value is None else str(raw_value)[:2000]
    available = sorted(
        name for name in fetched if name not in ("status", "ok", "error", "value")
    )

    record = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "block": block,
        "key": key,
        "value": stored,
        "found": found,
        "source": str(fetched.get("source") or "config block"),
        "lookup": "%s.%s" % (block, key),
        "available_keys": json.dumps(available),
        "available_key_count": len(available),
    }
    return {"ok": True, "record": record}
