"""Formula engine: certified kernel definitions, evaluated by code.

Every formula this product can answer with is already in the product kernel
(``universal_definitions.json``). Nothing is re-implemented here and no
improvised formula is introduced: this module resolves a definition by
address and evaluates its expression with ``safe_eval``. A missing grounded
input is reported as UNKNOWN naming the inputs -- the engine never invents a
number.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.cerebrum_product_kernel.formulas import load_base_definitions
from app.cerebrum_product_kernel.formulas.evaluator import MissingInput, safe_eval

AUTHORITY = "certified"
LAYER = 1
LABEL = "Certified"


def _load() -> Dict[str, Dict[str, Any]]:
    raw = load_base_definitions()
    rows = raw.get("definitions") if isinstance(raw, dict) else None
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("key"):
            continue
        key = str(row["key"])
        out[key] = dict(row, set_id=raw.get("set_id") or "universal")
        short = str(row.get("id") or "")
        if short and short not in out:
            out[short] = out[key]
    return out


FORMULAS = _load()


def formula_ids() -> List[str]:
    return sorted({row["key"] for row in FORMULAS.values() if row.get("key")})


def describe(formula_id: str) -> Optional[Dict[str, Any]]:
    row = FORMULAS.get(str(formula_id))
    if not row:
        return None
    return {
        "id": str(formula_id),
        "key": row["key"],
        "name": row.get("name") or row.get("id"),
        "expression": row.get("expression"),
        "inputs": list(row.get("inputs") or []),
        "output": row.get("output"),
        "authority": AUTHORITY,
        "label": LABEL,
        "layer": LAYER,
        "provenance": row.get("provenance"),
    }


def evaluate(formula_id: str, inputs: Dict[str, Any] | None = None) -> Dict[str, Any]:
    row = FORMULAS.get(str(formula_id))
    if row is None:
        return {
            "status": "unknown",
            "formula_id": str(formula_id),
            "error": "formula_not_defined",
            "authority": AUTHORITY,
        }
    given = dict(inputs or {})
    missing = [name for name in (row.get("inputs") or []) if name not in given]
    if missing:
        return {
            "status": "unknown",
            "formula_id": row["key"],
            "missing_inputs": missing,
            "authority": AUTHORITY,
            "label": LABEL,
            "message": "grounded input(s) missing; no number is invented",
        }
    values: Dict[str, float] = {}
    for name in row.get("inputs") or []:
        try:
            values[name] = float(given[name])
        except (TypeError, ValueError):
            return {
                "status": "unknown",
                "formula_id": row["key"],
                "error": f"input {name!r} is not numeric",
                "authority": AUTHORITY,
            }
    try:
        value = safe_eval(str(row.get("expression") or ""), values)
    except MissingInput as exc:
        return {
            "status": "unknown",
            "formula_id": row["key"],
            "missing_inputs": [str(exc)],
            "authority": AUTHORITY,
        }
    return {
        "status": "evaluated",
        "formula_id": row["key"],
        "name": row.get("name") or row.get("id"),
        "expression": row.get("expression"),
        "inputs": values,
        "value": float(value),
        "output": row.get("output"),
        "authority": AUTHORITY,
        "label": LABEL,
        "layer": LAYER,
        "provenance": row.get("provenance"),
    }
