"""The single dispatch path from a capability handler to a Store block.

A handler calls ``execute(block_id, payload, action=...)`` with the action as
a keyword. Payload keys stay domain data; they are never read as the action.
A block exception becomes a typed error envelope, so a handler can fail closed
on it instead of reporting success around a failed call.
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, Optional

from app.block_inputs import BLOCK_DEFAULT_ACTIONS

BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {
    block_id: {"default_action": default}
    for block_id, default in BLOCK_DEFAULT_ACTIONS.items()
}

_MODULES: Dict[str, Any] = {}


def load_block(block_id: str) -> Any:
    module = _MODULES.get(block_id)
    if module is None:
        module = importlib.import_module(f"vendor.blocks.{block_id}.block")
        _MODULES[block_id] = module
    return module


def execute(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run one block operation and return its answer as a dict."""
    try:
        module = load_block(block_id)
    except Exception as exc:  # noqa: BLE001 -- the envelope carries the reason
        return {"status": "error", "block": block_id, "action": action,
                "error": f"{type(exc).__name__}: {exc}"}
    kwargs: Dict[str, Any] = {"input": payload if payload is not None else {}}
    if action is not None:
        kwargs["action"] = action
    for key, value in (params or {}).items():
        kwargs.setdefault(key, value)
    try:
        answer = module.run(**kwargs)
    except Exception as exc:  # noqa: BLE001 -- fail closed, never raise at the edge
        return {"status": "error", "block": block_id, "action": action,
                "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(answer, dict):
        return {"status": "success", "block": block_id, "action": action,
                "result": answer}
    out = dict(answer)
    out.setdefault("block", block_id)
    if out.get("status") == "error" or out.get("ok") is False:
        out["status"] = "error"
    else:
        out.setdefault("status", "success")
    return out
