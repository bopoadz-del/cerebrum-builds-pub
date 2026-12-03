"""The product's block loader and execution boundary.

Locked blocks are loaded from the exact path ``blocks.lock.json`` names and
from nowhere else. A missing locked block is an error at start-up, never a
silent fallback. ``execute`` normalises the block's answer so a caller can
fail closed on it without parsing prose.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = ROOT / "blocks.lock.json"

BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {}
_LOADED: Dict[str, Any] = {}
_LOCKED: Optional[Dict[str, Any]] = None


class BlockLoadError(RuntimeError):
    pass


def _lock() -> Dict[str, Any]:
    global _LOCKED
    if _LOCKED is None:
        try:
            _LOCKED = json.loads(LOCK_FILE.read_text(encoding="utf-8")).get("blocks", {})
        except (OSError, ValueError) as exc:
            raise BlockLoadError("blocks.lock.json is unreadable: %s" % exc) from exc
    return _LOCKED


def locked_path(block_id: str) -> Path:
    entry = _lock().get(block_id)
    if not entry or not entry.get("path"):
        raise BlockLoadError("block %r is not locked in blocks.lock.json" % (block_id,))
    path = (ROOT / entry["path"] / "block.py").resolve()
    vendor_root = (ROOT / "vendor" / "blocks").resolve()
    if vendor_root not in path.parents:
        raise BlockLoadError("block %r resolves outside vendor/blocks: %s" % (block_id, path))
    return path


def load_block(block_id: str):
    """Load a locked block module from its locked path (cached per process)."""
    if block_id in _LOADED:
        return _LOADED[block_id]
    path = locked_path(block_id)
    if not path.is_file():
        raise BlockLoadError("locked block %r is missing at %s" % (block_id, path))
    module_name = "locked_block_%s" % str(block_id).replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise BlockLoadError("cannot load locked block %r from %s" % (block_id, path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _LOADED[block_id] = module
    return module


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _instance(block_id: str, module, config: Optional[Dict[str, Any]] = None):
    cls = module.get_block(block_id)
    try:
        return cls(None, dict(config or {}))
    except TypeError:
        return cls()


def _error(block_id: str, action: Optional[str], message: str, result: Any = None) -> Dict[str, Any]:
    return {
        "status": "error",
        "block": block_id,
        "action": action,
        "error": message,
        "result": result,
    }


def execute(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Execute a locked block and return a normalised answer.

    ``action`` is always a keyword; it is never folded into the payload.
    """
    data = dict(payload or {})
    data.update(kwargs)
    extra = dict(params or {})
    if action is not None:
        extra["action"] = action
    try:
        module = load_block(block_id)
        instance = _instance(block_id, module, config)
        envelope = _run_async(instance.execute(data, extra))
    except Exception as exc:  # a block that cannot run is a failed block
        return _error(block_id, action, "%s: %s" % (type(exc).__name__, exc))

    if not isinstance(envelope, dict):
        return _error(block_id, action, "block returned a non-mapping answer", envelope)

    result = envelope.get("result", envelope)
    if envelope.get("status") == "error" or (
        isinstance(result, dict) and result.get("status") == "error"
    ):
        message = result.get("error") if isinstance(result, dict) else str(result)
        return _error(block_id, action, message or "block refused", result)
    if isinstance(result, dict) and result.get("error"):
        return _error(block_id, action, str(result.get("error")), result)
    return {
        "status": "success",
        "block": block_id,
        "action": action,
        "result": result,
        "confidence": envelope.get("confidence"),
    }
