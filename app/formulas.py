"""Kernel formula access (definition lookup + safe evaluation).

Every formula this product uses is a kernel definition, by address; no
formula is improvised here. The evaluator is the kernel's own safe arithmetic
evaluator -- no eval(), no typed constant, inputs supplied by the caller.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.cerebrum_product_kernel.formulas.evaluator import MissingInput, safe_eval

ROOT = Path(__file__).resolve().parents[1]
_DEFINITIONS_PATH = ROOT / "app/cerebrum_product_kernel/formulas/universal_definitions.json"
_DEFINITIONS: Optional[List[Dict[str, Any]]] = None


def definitions() -> List[Dict[str, Any]]:
    global _DEFINITIONS
    if _DEFINITIONS is None:
        data = json.loads(_DEFINITIONS_PATH.read_text(encoding="utf-8"))
        _DEFINITIONS = list(data.get("definitions") or [])
    return _DEFINITIONS


def definition(key: str) -> Dict[str, Any]:
    for item in definitions():
        if item.get("key") == key or item.get("id") == key:
            return item
    raise KeyError("no kernel definition: %s" % key)


def evaluate(key: str, variables: Dict[str, float]) -> Dict[str, Any]:
    item = definition(key)
    value = safe_eval(item["expression"], dict(variables))
    return {
        "key": item["key"],
        "label": item.get("name") or item["id"],
        "value": value,
        "expression": item["expression"],
        "inputs": list(item.get("inputs") or []),
        "authority": "3 formulas",
        "source": "kernel:%s" % item["key"],
    }


__all__ = ["definition", "definitions", "evaluate", "MissingInput"]
