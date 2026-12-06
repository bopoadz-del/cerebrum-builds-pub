"""Block loader and the one execute() door.

Locked blocks are loaded from the exact paths ``blocks.lock.json`` pins, and
from nowhere else. ``execute`` passes the action as a keyword, never inside
the payload dict, and flattens the payload so a Store block receives the
record it reads at the top level.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any, Dict

_ROOT = Path(__file__).resolve().parents[1]
_LOCK_PATH = _ROOT / "blocks.lock.json"

_BLOCK_PATHS: Dict[str, str] = {}
try:
    _lock = json.loads(_LOCK_PATH.read_text(encoding="utf-8"))
    for block_id, entry in (_lock.get("blocks") or {}).items():
        rel = str((entry or {}).get("path") or "").strip()
        if rel:
            _BLOCK_PATHS[str(block_id)] = rel
except (OSError, ValueError):
    _BLOCK_PATHS = {}

_CACHE: Dict[str, Any] = {}


def block_path(block_id: str) -> Path:
    rel = _BLOCK_PATHS.get(str(block_id))
    if not rel:
        raise RuntimeError(f"block {block_id!r} is not pinned in blocks.lock.json")
    path = (_ROOT / rel / "block.py").resolve()
    if not path.is_file():
        raise RuntimeError(f"locked block {block_id!r} is missing at {path}")
    return path


def load_block(block_id: str):
    block_id = str(block_id)
    if block_id in _CACHE:
        return _CACHE[block_id]
    path = block_path(block_id)
    spec = importlib.util.spec_from_file_location(f"product_locked_block_{block_id}", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load locked block {block_id!r} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _CACHE[block_id] = module
    return module


def execute(block_id: str, payload: Any = None, action: Any = None, **params: Any) -> Dict[str, Any]:
    module = load_block(block_id)
    hal_cls = getattr(module, "_OfflineHal", None)
    if hal_cls is not None and not hasattr(hal_cls, "detect"):
        class _Profile:
            value = "cpu"

        hal_cls.detect = lambda self: _Profile()
    call: Dict[str, Any] = {}
    if isinstance(payload, dict):
        call.update(payload)
    call["input"] = payload if payload is not None else {}
    if action is not None:
        call["action"] = action
    call.update(params)
    try:
        result = module.run(**call)
    except Exception as exc:  # fail loud to the handler, never a silent truth
        return {
            "status": "error",
            "block": str(block_id),
            "error": f"{type(exc).__name__}: {exc}",
        }
    return result if isinstance(result, dict) else {"result": result}


def _contracts() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for block_id, rel in _BLOCK_PATHS.items():
        try:
            data = json.loads((_ROOT / rel / "block.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        reads = []
        for item in data.get("inputs") or []:
            name = (item or {}).get("name")
            if isinstance(name, str):
                reads.append(name)
        out[block_id] = {"input_keys_read_by_block": reads}
    return out


BLOCK_CONTRACTS = _contracts()
BLOCK_IDS = sorted(_BLOCK_PATHS)
