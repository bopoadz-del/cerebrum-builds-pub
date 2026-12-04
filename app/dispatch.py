"""Block dispatch: load a locked, vendored block and execute one action.

Blocks are action-dispatched: the action travels as a keyword argument,
never inside the payload record. A block refusal is returned as a typed
error envelope so a capability can fail closed (ok=false) instead of
reporting success over a failed dependency.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from app import config

_ROOT = Path(__file__).resolve().parents[1]
_LOCKED: Dict[str, str] = {
    "audit": "vendor/blocks/audit/block.py",
    "local_drive": "vendor/blocks/local_drive/block.py",
}
_MODULES: Dict[str, Any] = {}
_LOCK = threading.Lock()

BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {
    "local_drive": "list",
    "audit": "log",
}

# What each block reads from the record it is given (the probe reads this to
# explain an envelope-shape refusal; it is not a dispatch table).
BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {
    "local_drive": {
        "input_keys_read_by_block": [
            "path",
            "folder_path",
            "file_path",
            "content",
            "operation",
            "limit",
        ]
    },
    "audit": {
        "input_keys_read_by_block": [
            "event",
            "action_name",
            "category",
            "resource_type",
            "resource_id",
            "status",
            "details",
            "principal_id",
            "user_id",
            "project_id",
            "tenant_id",
        ]
    },
}


def _locked_path(block_id: str) -> Path:
    relative = _LOCKED.get(block_id)
    lock_file = _ROOT / "blocks.lock.json"
    if lock_file.is_file():
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
            declared = ((data.get("blocks") or {}).get(block_id) or {}).get("path")
            if declared:
                relative = str(declared) + "/block.py"
        except (OSError, ValueError):
            pass
    if not relative:
        raise KeyError("block %s is not locked into this product" % block_id)
    path = (_ROOT / relative).resolve()
    if not path.is_file():
        raise FileNotFoundError("locked block %s is missing at %s" % (block_id, path))
    return path


def load_block(block_id: str):
    """Import the block module from its locked path, and from nowhere else."""
    with _LOCK:
        if block_id in _MODULES:
            return _MODULES[block_id]
        path = _locked_path(block_id)
        name = "vendor_locked_block_" + str(block_id).replace("-", "_")
        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:
            raise ImportError("cannot load locked block %s from %s" % (block_id, path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _MODULES[block_id] = module
        return module


def default_action(block_id: str) -> Optional[str]:
    return BLOCK_DEFAULT_ACTIONS.get(block_id)


def execute(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Run one action on a block; a failure becomes a typed error envelope."""
    if action is None:
        action = default_action(block_id)
    if os.environ.get("LOCAL_DRIVE_ROOT") is None:
        os.environ["LOCAL_DRIVE_ROOT"] = str(config.local_drive_root())
    module = load_block(block_id)
    record = payload if isinstance(payload, dict) else {}
    call: Dict[str, Any] = {"input": record}
    call.update(dict(params or {}))
    call.update(kwargs)
    if action is not None:
        call.setdefault("action", action)
        # local_drive names its dispatch field "operation"; audit names it
        # "action". Supplying both names is the adapter between the two
        # block contracts, not a per-case branch.
        call.setdefault("operation", action)
    try:
        result = module.run(**call)
    except Exception as exc:  # noqa: BLE001 -- the envelope carries the refusal
        return {
            "status": "error",
            "block": block_id,
            "action": action,
            "error": "%s: %s" % (type(exc).__name__, exc),
        }
    if not isinstance(result, dict):
        return {
            "status": "error",
            "block": block_id,
            "action": action,
            "error": "block returned %s, not a result object" % type(result).__name__,
        }
    if result.get("status") in ("error", "failed"):
        return {
            "status": "error",
            "block": block_id,
            "action": action,
            "error": str(result.get("error") or "block refused the request"),
        }
    return result
