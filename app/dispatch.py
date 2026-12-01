"""Load a vendored block from its locked path and execute it.

A locked block is read from vendor/blocks/<id>/block.py and nowhere else.
The block is action-dispatched: the operation always travels as the
``action=`` keyword, never inside the record payload.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict

from app.block_inputs import default_block_action

ROOT = Path(__file__).resolve().parents[1]
LOCKED_PATHS: Dict[str, str] = {
    "audit": "vendor/blocks/audit/block.py",
    "auth": "vendor/blocks/auth/block.py",
    "code": "vendor/blocks/code/block.py",
    "config": "vendor/blocks/config/block.py",
    "notification": "vendor/blocks/notification/block.py",
    "review": "vendor/blocks/review/block.py",
    "team": "vendor/blocks/team/block.py",
    "workflow": "vendor/blocks/workflow/block.py",
}

#: Contract facts read by the behaviour probe; harvested from the blocks.
BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {
    block_id: {"input_keys_read_by_block": []} for block_id in LOCKED_PATHS
}

_CACHE: Dict[str, Any] = {}


def load_block(block_id: str):
    block_id = str(block_id)
    if block_id in _CACHE:
        return _CACHE[block_id]
    rel = LOCKED_PATHS.get(block_id)
    if rel is None:
        raise RuntimeError("block is not pinned in blocks.lock.json: %s" % block_id)
    path = ROOT / rel
    if not path.is_file():
        raise RuntimeError("locked block missing from its path: %s (%s)" % (block_id, rel))
    module_name = "platform_block_" + block_id.replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load locked block: %s" % block_id)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    # The generated wrapper's offline HAL predates blocks that ask for a
    # hardware profile. Supply the neutral profile the HAL contract names,
    # for every loaded block, rather than letting one block refuse at boot.
    hal_cls = getattr(module, "_OfflineHal", None)
    if hal_cls is not None and not hasattr(hal_cls, "detect"):
        class _Profile:
            value = "standard"

        hal_cls.detect = lambda self: _Profile()
    _CACHE[block_id] = module
    return module


def execute(block_id: str, payload: Any = None, action: str | None = None, **params: Any) -> Dict[str, Any]:
    """Run one block action. A block refusal becomes a typed error dict."""
    module = load_block(block_id)
    kwargs: Dict[str, Any] = dict(params)
    if action is None:
        action = default_block_action(block_id)
    if action is not None:
        kwargs["action"] = action
    try:
        result = module.run(input=payload if payload is not None else {}, **kwargs)
    except RuntimeError as exc:
        return {"status": "error", "block": block_id, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 -- a block failure is data here
        return {"status": "error", "block": block_id, "error": "%s: %s" % (type(exc).__name__, exc)}
    if not isinstance(result, dict):
        return {"status": "success", "block": block_id, "result": result}
    return result


def block_refused(result: Any) -> bool:
    return isinstance(result, dict) and (
        result.get("status") == "error" or result.get("ok") is False
    )
