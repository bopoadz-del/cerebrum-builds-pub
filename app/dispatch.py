"""The only path from a capability to a vendored Store block.

Blocks are locked to one path each (``blocks.lock.json``): a locked block
absent from its path is an error raised at load, never a fallback to a copy
or a package import. ``execute`` passes the operation as the ``action``
keyword -- never inside the payload dict -- and fails closed with a typed
error envelope when the block refuses.
"""

from __future__ import annotations

import importlib.util
import json
import threading
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {}
_DEFAULT_ACTIONS: Dict[str, str] = {}
_MODULES: Dict[str, Any] = {}
_LOCK = threading.Lock()


def _lock_map() -> Dict[str, str]:
    path = ROOT / "blocks.lock.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {block_id: entry["path"] for block_id, entry in (data.get("blocks") or {}).items()}


_LOCKED = _lock_map()


def locked_path(block_id: str) -> Path:
    rel = _LOCKED.get(block_id)
    if not rel:
        raise RuntimeError("block %r is not in blocks.lock.json" % (block_id,))
    path = ROOT / rel / "block.py"
    if not path.is_file():
        raise RuntimeError("locked block %r is absent from %s" % (block_id, rel))
    return path


def load_block(block_id: str):
    with _LOCK:
        module = _MODULES.get(block_id)
        if module is not None:
            return module
        path = locked_path(block_id)
        name = "app._locked_blocks.%s" % block_id
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError("locked block %r cannot be loaded from %s" % (block_id, path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not hasattr(module, "run"):
            raise RuntimeError("locked block %r has no run()" % (block_id,))
        _MODULES[block_id] = module
        return module


def _declared_default(block_id: str) -> Optional[str]:
    rel = _LOCKED.get(block_id)
    if not rel:
        return None
    manifest = ROOT / rel / "block.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for item in data.get("inputs") or []:
        if item.get("name") in ("action", "operation") and item.get("default"):
            return str(item["default"])
    return None


def default_action(block_id: str) -> Optional[str]:
    if block_id not in _DEFAULT_ACTIONS:
        value = _declared_default(block_id)
        if value:
            _DEFAULT_ACTIONS[block_id] = value
    return _DEFAULT_ACTIONS.get(block_id)


def execute(block_id: str, payload: Optional[Dict[str, Any]] = None,
            action: Optional[str] = None, params: Optional[Dict[str, Any]] = None,
            **kwargs: Any) -> Dict[str, Any]:
    call_params: Dict[str, Any] = dict(params or {})
    call_params.update(kwargs)
    if action is not None:
        call_params["action"] = action
    data = payload if isinstance(payload, dict) else {}
    try:
        module = load_block(block_id)
        answer = module.run(input=data, **call_params)
    except Exception as exc:  # a refusal is data, not a traceback
        return {
            "status": "error",
            "block": block_id,
            "action": call_params.get("action"),
            "error": "%s: %s" % (type(exc).__name__, exc),
        }
    if isinstance(answer, dict):
        return answer
    return {"status": "success", "result": answer}


def ok(answer: Dict[str, Any]) -> bool:
    """A block accepted the input.

    A refusal is typed: status "error", ok false, or a bare ``error`` the
    block returned without an envelope. ``error_kind: "unavailable"`` is the
    declared placeholder refusal (a provider nobody configured), which is
    reported to the caller rather than treated as a failed contract.
    """
    if not isinstance(answer, dict):
        return False
    if answer.get("status") == "error" or answer.get("ok") is False:
        return False
    if answer.get("error") and answer.get("error_kind") != "unavailable":
        return False
    return True


def refusal(answer: Dict[str, Any]) -> str:
    if isinstance(answer, dict):
        return str(answer.get("error") or answer.get("status") or "block refused")
    return "block refused"
