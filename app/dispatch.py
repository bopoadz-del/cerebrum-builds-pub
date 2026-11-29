"""Block loader and dispatcher.

Locked blocks are loaded from the exact path pinned in blocks.lock.json and
from nowhere else. A missing locked path is an error at start-up.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app import authority as authority_rules

ROOT = Path(__file__).resolve().parents[1]

LOCKED_PATHS: Dict[str, str] = {
    "audit": "vendor/blocks/audit/block.py",
    "audit_chain": "vendor/blocks/audit_chain/block.py",
    "code": "vendor/blocks/code/block.py",
    "config": "vendor/blocks/config/block.py",
    "dashboard": "vendor/blocks/dashboard/block.py",
    "dispatch_matching": "vendor/blocks/dispatch_matching/block.py",
    "email": "vendor/blocks/email/block.py",
    "google_drive": "vendor/blocks/google_drive/block.py",
    "insurance": "vendor/blocks/insurance/block.py",
    "local_drive": "vendor/blocks/local_drive/block.py",
    "notification": "vendor/blocks/notification/block.py",
    "payment_escrow": "vendor/blocks/payment_escrow/block.py",
    "review": "vendor/blocks/review/block.py",
    "search": "vendor/blocks/search/block.py",
    "task_listing": "vendor/blocks/task_listing/block.py",
    "transaction_state_machine": "vendor/blocks/transaction_state_machine/block.py",
    "vendor_catalog": "vendor/blocks/vendor_catalog/block.py",
    "version": "vendor/blocks/version/block.py",
    "webhook": "vendor/blocks/webhook/block.py",
}

BLOCK_CONTRACTS: Dict[str, Dict[str, Any]] = {}
_MODULES: Dict[str, Any] = {}


def _contract(block_id: str) -> Dict[str, Any]:
    if block_id in BLOCK_CONTRACTS:
        return BLOCK_CONTRACTS[block_id]
    path = ROOT / "vendor" / "blocks" / block_id / "block.json"
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        spec = {}
    contract = {
        "inputs": [item.get("name") for item in spec.get("inputs", [])],
        "defaults": {
            item.get("name"): item.get("default")
            for item in spec.get("inputs", [])
            if item.get("default") is not None
        },
        "options": {
            item.get("name"): item.get("options")
            for item in spec.get("inputs", [])
            if item.get("options")
        },
    }
    BLOCK_CONTRACTS[block_id] = contract
    return contract


def load_block(block_id: str):
    block_id = str(block_id)
    if block_id in _MODULES:
        return _MODULES[block_id]
    relative = LOCKED_PATHS.get(block_id)
    if not relative:
        raise KeyError("block is not locked for this product: %s" % block_id)
    path = (ROOT / relative).resolve()
    if not path.is_file():
        raise FileNotFoundError("locked block path is missing: %s" % relative)
    name = "locked_block_" + block_id
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load locked block %s from %s" % (block_id, relative))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    _install_host_hal(module)
    _MODULES[block_id] = module
    return module


def _install_host_hal(module: Any) -> None:
    """Supply the host HAL methods the vendored adapter's offline HAL omits.

    A generated platform has no hardware-detect host; the block still asks its
    HAL for the profile at construction. The dispatcher is the host, so it
    answers that contract rather than weakening the block.
    """
    hal_cls = getattr(module, "_OfflineHal", None)
    if hal_cls is None or hasattr(hal_cls, "detect"):
        return

    class _HardwareProfile:
        value = "cloud"

    def detect(self: Any) -> Any:
        return _HardwareProfile()

    hal_cls.detect = detect


def execute(
    block_id: str,
    payload: Optional[Any] = None,
    action: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    **extra: Any,
) -> Dict[str, Any]:
    module = load_block(block_id)
    kwargs: Dict[str, Any] = {}
    if isinstance(payload, dict):
        kwargs.update(payload)
    elif payload is not None:
        kwargs["input"] = payload
    if params:
        kwargs.update(params)
    kwargs.update(extra)
    if action is not None:
        kwargs["action"] = action
    runner = getattr(module, "run", None)
    if not callable(runner):
        raise AttributeError("locked block %s has no run()" % block_id)
    result = runner(**kwargs)
    return result if isinstance(result, dict) else {"result": result}


def available_blocks() -> list[str]:
    return sorted(LOCKED_PATHS)


# --------------------------------------------------------------- envelopes
#: The one result envelope every action dispatch returns through. The handler
#: payload keeps the stable key ``record``; ``authority`` names the layer that
#: produced the answer; ``formula`` is null unless a declared formula computed
#: something, and otherwise carries its provenance.
ENVELOPE_VERSION = "result_envelope.v1"
AUTHORITY_KEY = "authority"
FORMULA_KEY = "formula"
PAYLOAD_KEY = "record"


def _normalise_formula(value: Any) -> Optional[Dict[str, Any]]:
    """Coerce a formula provenance (or a list of them) to the envelope shape."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        blocks = [item for item in (_normalise_formula(entry) for entry in value) if item]
        if not blocks:
            return None
        if len(blocks) == 1:
            return blocks[0]
        primary = dict(blocks[0])
        primary["related"] = blocks[1:]
        return primary
    if isinstance(value, str):
        return {"formula_id": value, "version": None, "inputs_digest": None, "outputs": {}}
    if not isinstance(value, dict):
        return None
    if value.get("formulas") and "formula_id" not in value:
        return _normalise_formula(value.get("formulas"))
    out = dict(value)
    out.setdefault("formula_id", out.get("id"))
    out.setdefault("version", None)
    out.setdefault("inputs_digest", None)
    out.setdefault("outputs", {})
    return out


def _layer_for(payload: Dict[str, Any], formula: Optional[Dict[str, Any]], block_ids: List[str], layer: Optional[str]) -> str:
    if layer:
        return str(layer)
    declared = str(payload.get("authority_layer") or "").strip()
    if declared:
        return declared
    if payload.get("ok") is False:
        return "handler"
    if formula is not None:
        return "formula"
    if block_ids:
        return "block"
    return "handler"


def authority_block(
    capability_id: str = "",
    *,
    layer: Optional[str] = None,
    source: Optional[str] = None,
    block_ids: Optional[List[str]] = None,
    formula: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Resolve the producer layer into the authority sub-object."""
    return authority_rules.describe(
        layer or "handler",
        source=source or ("app.actions.%s.handle" % capability_id if capability_id else "app.dispatch"),
        capability_id=capability_id,
        block_ids=list(block_ids or []),
        formula=formula,
    )


def result_envelope(
    result: Any,
    *,
    capability_id: str = "",
    block_ids: Optional[List[str]] = None,
    source: Optional[str] = None,
    layer: Optional[str] = None,
    formula: Any = None,
    ok: Optional[bool] = None,
    kernel: Any = None,
) -> Dict[str, Any]:
    """Wrap any handler result in the one mandatory envelope.

    Idempotent: an already-enveloped dict (one carrying ``authority``) is
    merged, never double-wrapped.
    """
    payload: Dict[str, Any] = dict(result) if isinstance(result, dict) else {"ok": result is not None, "value": result}
    blocks = list(block_ids if block_ids is not None else payload.get("block_ids") or [])
    formula_block = _normalise_formula(formula if formula is not None else payload.get(FORMULA_KEY))
    if ok is None:
        ok = payload.get("ok", True) is not False

    if isinstance(payload.get(AUTHORITY_KEY), dict):
        envelope = dict(payload)
        envelope["ok"] = bool(ok) if ok is not None else bool(payload.get("ok", True))
        envelope.setdefault(PAYLOAD_KEY, None)
        resolved = authority_block(
            capability_id,
            layer=_layer_for(payload, formula_block, blocks, layer),
            source=source,
            block_ids=blocks,
            formula=formula_block,
        )
        resolved.update({key: value for key, value in payload[AUTHORITY_KEY].items() if value not in (None, "", [], {})})
        envelope[AUTHORITY_KEY] = resolved
        envelope[FORMULA_KEY] = formula_block
        envelope.setdefault("id", (envelope.get(PAYLOAD_KEY) or {}).get("id") if isinstance(envelope.get(PAYLOAD_KEY), dict) else None)
        envelope.setdefault("envelope", ENVELOPE_VERSION)
        if kernel is not None:
            envelope["kernel"] = kernel
        return envelope

    envelope = dict(payload)
    envelope["ok"] = bool(ok)
    envelope.setdefault(PAYLOAD_KEY, None)
    envelope.setdefault(
        "id",
        (envelope.get(PAYLOAD_KEY) or {}).get("id") if isinstance(envelope.get(PAYLOAD_KEY), dict) else None,
    )
    envelope[FORMULA_KEY] = formula_block
    envelope[AUTHORITY_KEY] = authority_block(
        capability_id,
        layer=_layer_for(payload, formula_block, blocks, layer),
        source=source,
        block_ids=blocks,
        formula=formula_block,
    )
    envelope["envelope"] = ENVELOPE_VERSION
    if kernel is not None:
        envelope["kernel"] = kernel
    return envelope


def dispatch_action(
    capability_id: str,
    handler: Callable[[Dict[str, Any]], Any],
    payload: Optional[Dict[str, Any]],
    *,
    block_ids: Optional[List[str]] = None,
    source: Optional[str] = None,
    kernel: Any = None,
) -> Dict[str, Any]:
    """Run one capability handler and return its result through the envelope."""
    data = dict(payload or {})
    try:
        raw = handler(data)
    except Exception as exc:  # noqa: BLE001 -- a refusal is data, never a 500
        raw = {"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
    return result_envelope(
        raw,
        capability_id=capability_id,
        block_ids=block_ids,
        source=source,
        layer="handler" if isinstance(raw, dict) and raw.get("ok") is False else None,
        kernel=kernel,
    )
