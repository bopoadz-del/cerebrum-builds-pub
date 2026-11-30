"""Block loading and execution.

Locked blocks are loaded from their exact vendored file and nowhere else.
Each block exposes a synchronous ``run(**kwargs)`` adapter; this module
keeps one instance per block id so stateful blocks (catalog, dispatch,
state machine) can be driven across the steps of one capability.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).resolve().parents[1]
_LOCK = _ROOT / "blocks.lock.json"

LOCKED_BLOCKS: Dict[str, str] = {}


def _load_lock() -> Dict[str, str]:
    try:
        data = json.loads(_LOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("blocks.lock.json is unreadable: %s" % exc) from exc
    blocks = data.get("blocks") or {}
    paths = {}
    for block_id, meta in blocks.items():
        path = str((meta or {}).get("path") or "")
        if not path:
            raise RuntimeError("locked block %s has no path" % block_id)
        paths[str(block_id)] = path
    return paths


LOCKED_BLOCKS = _load_lock()

_MODULES: Dict[str, Any] = {}
_INSTANCES: Dict[str, Any] = {}
_LOCKS: Dict[str, threading.Lock] = {}
_DEFAULTS: Dict[str, Optional[str]] = {}


def locked_path(block_id: str) -> Path:
    rel = LOCKED_BLOCKS.get(block_id)
    if not rel:
        raise KeyError("block %r is not locked for this product" % (block_id,))
    path = (_ROOT / rel / "block.py").resolve()
    if not path.is_file():
        raise RuntimeError("locked block %s is absent from %s" % (block_id, rel))
    return path


def load_block(block_id: str):
    """Import the block adapter from its locked file only."""
    if block_id in _MODULES:
        return _MODULES[block_id]
    path = locked_path(block_id)
    spec = importlib.util.spec_from_file_location("locked_block_" + block_id, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load locked block %s" % block_id)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULES[block_id] = module
    return module


def _instance(block_id: str):
    if block_id in _INSTANCES:
        return _INSTANCES[block_id]
    module = load_block(block_id)
    block_cls = module.get_block(block_id)
    factory = getattr(module, "_instantiate_store_block", None)
    instance = factory(block_cls) if callable(factory) else block_cls()
    _INSTANCES[block_id] = instance
    return instance


def _registry_module_path(block_id: str) -> Optional[Path]:
    try:
        from vendor.cerebrum import blocks as registry

        module_path, _class_name = registry._BLOCK_DEFS[block_id]  # noqa: SLF001
    except Exception:
        return None
    return _ROOT / (module_path.replace(".", "/") + ".py")


_MEMORY_DEFAULT = re.compile(
    r'params\.get\(\s*[\'"](?:action|operation)[\'"]\s*,\s*[\'"]([A-Za-z0-9_\-]+)[\'"]'
)


def default_block_action(block_id: str) -> Optional[str]:
    """The action the block's own contract declares, read from it.

    block.json first (an input named action/operation with a default); else
    the default the block's code passes to params.get; else None for a block
    whose code reads no action at all.
    """
    if block_id in _DEFAULTS:
        return _DEFAULTS[block_id]
    value: Optional[str] = None
    rel = LOCKED_BLOCKS.get(block_id)
    if rel:
        try:
            meta = json.loads((_ROOT / rel / "block.json").read_text(encoding="utf-8"))
            for item in meta.get("inputs") or []:
                if item.get("name") in ("action", "operation") and item.get("default"):
                    value = str(item["default"])
                    break
        except (OSError, ValueError):
            value = None
    if value is None:
        source_path = _registry_module_path(block_id)
        if source_path and source_path.is_file():
            text = source_path.read_text(encoding="utf-8", errors="replace")
            match = _MEMORY_DEFAULT.search(text)
            if match:
                value = match.group(1)
    _DEFAULTS[block_id] = value
    return value


BLOCK_DEFAULT_ACTIONS: Dict[str, Optional[str]] = {
    block_id: default_block_action(block_id) for block_id in LOCKED_BLOCKS
}

BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {}
for _block_id, _rel in LOCKED_BLOCKS.items():
    try:
        _meta = json.loads((_ROOT / _rel / "block.json").read_text(encoding="utf-8"))
        _keys = [str(i.get("name")) for i in (_meta.get("inputs") or []) if i.get("name")]
    except (OSError, ValueError):
        _keys = []
    BLOCK_CONTRACTS[_block_id] = {
        "input_keys_read_by_block": _keys + ["action", "operation"],
    }
del _block_id, _rel


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor() as pool:
        return pool.submit(asyncio.run, coro).result()


def execute(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
):
    """Run one operation on a locked block.

    Returns the block's own result dict. An error envelope is returned as a
    dict with status "error" so the calling capability can refuse without
    inventing a success.
    """
    lock = _LOCKS.setdefault(block_id, threading.Lock())
    with lock:
        instance = _instance(block_id)
        call_params = dict(params or {})
        if action is not None:
            call_params["action"] = action
            call_params.setdefault("operation", action)
        envelope = _run_async(instance.execute(dict(payload or {}), call_params))
    if not isinstance(envelope, dict):
        return {"status": "error", "error": "block %s returned no envelope" % block_id}
    inner = envelope.get("result")
    if envelope.get("status") == "error":
        out = dict(inner) if isinstance(inner, dict) else {"error": str(inner)}
        out.setdefault("status", "error")
        return out
    if isinstance(inner, dict):
        return inner
    return {"status": "success", "result": inner}
