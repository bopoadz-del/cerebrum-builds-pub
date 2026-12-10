"""Load and execute vendored Store blocks.

Every block is loaded from its locked path under ``vendor/blocks/<id>/``
(``block.py``) and from nowhere else.  The action of an action-dispatched
block travels as the ``action=`` keyword, never inside the record payload.
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, Optional

#: Input keys each block reads at the top level (harvested from block.json
#: inputs).  Used by the writer gate to recognise an envelope that is one
#: level too deep; never a per-capability contract.
BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {
    "database": {"input_keys_read_by_block": ["sql", "table", "params", "filters"]},
    "knowledge": {"input_keys_read_by_block": ["question", "query", "documents", "corpus"]},
    "storage": {"input_keys_read_by_block": ["content", "filename", "metadata"]},
    "team": {"input_keys_read_by_block": ["user_id", "name", "slug", "team_id"]},
    "audit": {"input_keys_read_by_block": ["event", "principal_id", "resource_type", "resource_id"]},
    "notification": {"input_keys_read_by_block": ["channel", "to", "subject", "message"]},
    "email": {"input_keys_read_by_block": ["to", "subject", "body"]},
    "billing": {"input_keys_read_by_block": ["metric", "quantity", "account_id"]},
    "dashboard": {"input_keys_read_by_block": ["widgets", "title"]},
}

_MODULES: Dict[str, Any] = {}


def locked_path(block_id: str) -> str:
    return "vendor/blocks/" + str(block_id) + "/block.py"


def load_block(block_id: str):
    """Import the block adapter from its locked path exactly once."""
    key = str(block_id)
    module = _MODULES.get(key)
    if module is not None:
        return module
    path = locked_path(key)
    from app import vendor_compat

    vendor_compat.install()
    try:
        module = importlib.import_module("vendor.blocks." + key + ".block")
    except ImportError as exc:  # a locked block absent from its path is fatal
        raise RuntimeError(f"locked block {key} is missing from {path}: {exc}") from exc
    declared = getattr(module, "__file__", "") or ""
    if path.replace("/", "") not in declared.replace("/", "").replace("\\", ""):
        raise RuntimeError(f"locked block {key} loaded from {declared}, not {path}")
    _MODULES[key] = module
    return module


def execute(
    block_id: str,
    payload: Optional[Dict[str, Any]] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Run one block.  ``action`` is a keyword; the payload never carries it."""
    module = load_block(block_id)
    call: Dict[str, Any] = {"input": dict(payload or {})}
    if action is not None:
        call["action"] = action
    if params:
        call.update(params)
    call.update(kwargs)
    result = module.run(**call)
    if isinstance(result, dict):
        return result
    return {"result": result}
