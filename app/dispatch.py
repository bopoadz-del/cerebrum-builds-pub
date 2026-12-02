"""Block dispatch: every vendored block loads from its locked path, and only
from there.

``blocks.lock.json`` pins each block to ``vendor/blocks/<id>/block.py``. A
locked block absent from its path is an error at first use, never a silent
fallback to a copy under ``app/``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "blocks.lock.json"

_LOADED: dict[str, ModuleType] = {}


class BlockError(RuntimeError):
    """A locked block is missing, unreadable, or failed its contract."""


def load_lock() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BlockError(f"blocks.lock.json is unreadable: {exc}") from exc
    return dict(data.get("blocks") or {})


def locked_path(block_id: str) -> Path:
    entries = load_lock()
    entry = entries.get(block_id)
    if not entry:
        raise BlockError(f"block {block_id!r} is not in blocks.lock.json")
    raw = str(entry.get("path") or "")
    if not raw:
        raise BlockError(f"block {block_id!r} has no locked path")
    path = (ROOT / raw).resolve()
    return path


def load_block(block_id: str) -> ModuleType:
    """Load one block from its locked path (cached per process)."""
    cached = _LOADED.get(block_id)
    if cached is not None:
        return cached
    path = locked_path(block_id)
    block_file = path / "block.py"
    if not block_file.is_file():
        raise BlockError(f"locked block {block_id!r} is missing at {block_file}")
    module_name = f"locked_block_{block_id}"
    spec = importlib.util.spec_from_file_location(module_name, block_file)
    if spec is None or spec.loader is None:
        raise BlockError(f"locked block {block_id!r} cannot be loaded from {block_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    loaded_from = Path(getattr(module, "__file__", "")).resolve()
    if loaded_from != block_file.resolve():
        raise BlockError(
            f"locked block {block_id!r} loaded from {loaded_from}, not its locked path"
        )
    if not callable(getattr(module, "run", None)):
        raise BlockError(f"locked block {block_id!r} exposes no run()")
    _LOADED[block_id] = module
    return module


def execute(
    block_id: str,
    payload: Any = None,
    *,
    action: str | None = None,
    params: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run one block. ``action`` is passed as a keyword, never in the payload."""
    module = load_block(block_id)
    call: dict[str, Any] = dict(params or {})
    call.update(kwargs)
    if action is not None:
        call["action"] = action
    call["input"] = {} if payload is None else payload
    result = module.run(**call)
    if not isinstance(result, dict):
        raise BlockError(f"block {block_id!r} returned {type(result).__name__}, not an object")
    return result
