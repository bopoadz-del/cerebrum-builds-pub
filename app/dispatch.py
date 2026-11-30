"""Block dispatch: every locked Store block loads from its locked path.

Blocks are called with action= as a keyword. A block that cannot reach a
provider it needs answers a typed unavailable result; every other block
failure is returned as error so the capability can fail closed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
BLOCK_DIRS = ROOT / "vendor" / "blocks"
_LOADED: Dict[str, Any] = {}
_PATHS: Dict[str, str] = {}
_LOCKS: Dict[str, threading.Lock] = {}
_LOCK_GUARD = threading.Lock()


def _lock(block_id: str) -> threading.Lock:
    with _LOCK_GUARD:
        return _LOCKS.setdefault(block_id, threading.Lock())

BLOCK_CONTRACTS: Dict[str, dict] = {}

_UNAVAILABLE_MARKERS = (
    "not authenticated", "no google credentials", "api key not configured",
    "no module named", "credential", "smtp", "sendgrid", "no_key_provided",
)


def _locked_paths() -> Dict[str, str]:
    try:
        lock = json.loads((ROOT / "blocks.lock.json").read_text(encoding="utf-8"))
        return {k: str(v.get("path")) for k, v in (lock.get("blocks") or {}).items()}
    except (OSError, ValueError):
        return {}


_PATHS = _locked_paths()


def load_block(block_id: str):
    if block_id in _LOADED:
        return _LOADED[block_id]
    rel = _PATHS.get(block_id)
    if rel:
        path = ROOT / rel / "block.py"
    else:
        path = BLOCK_DIRS / block_id / "block.py"
    if not path.is_file():
        raise RuntimeError(f"locked block {block_id!r} is absent from {path}")
    module_name = "app._vendor_blocks." + block_id
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"locked block {block_id!r} cannot be loaded from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _LOADED[block_id] = module
    BLOCK_CONTRACTS[block_id] = {"path": str(path)}
    return module


def _unavailable(block_id: str, action, error: str) -> Dict[str, Any]:
    lowered = error.lower()
    if any(marker in lowered for marker in _UNAVAILABLE_MARKERS):
        return {
            "status": "unavailable", "ok": True, "block": block_id,
            "action": action, "error_kind": "unavailable", "error": error,
            "settings": ["GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "SMTP_HOST"],
        }
    return {"status": "error", "ok": False, "block": block_id,
            "action": action, "error": error}


def execute(block_id: str, payload: Optional[Any] = None, *, action: Optional[str] = None,
            params: Optional[dict] = None, **kwargs) -> Dict[str, Any]:
    module = load_block(block_id)
    call: Dict[str, Any] = dict(kwargs)
    if payload is not None:
        call.setdefault("input", payload)
    if action is not None:
        call["action"] = action
    if params:
        for key, value in params.items():
            call.setdefault(key, value)
    try:
        with _lock(block_id):
            answer = module.run(**call)
    except Exception as exc:  # the block refused; surface a typed refusal
        return _unavailable(block_id, action, f"{type(exc).__name__}: {exc}")
    if isinstance(answer, dict):
        if answer.get("error_kind") == "unavailable":
            return {**answer, "status": "unavailable", "ok": True, "block": block_id}
        if "status" not in answer and answer.get("ok") is None:
            return {"status": "success", "ok": True, "block": block_id, "result": answer}
        return {"block": block_id, "action": action, **answer}
    return {"status": "success", "ok": True, "block": block_id, "result": answer}


def block_failed(result: Any) -> bool:
    if not isinstance(result, dict):
        return True
    if result.get("error_kind") == "unavailable" or result.get("status") == "unavailable":
        return False
    return result.get("status") == "error" or result.get("ok") is False
