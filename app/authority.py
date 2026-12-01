"""Authority layers for every answer this platform states.

Layer 1 certified > 2 documents > 3 formulas > 4 procedures.  A record
derived by a handler carries the layer it came from, so an operator can see
the basis of the number rather than guessing it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
LADDER_PATH = ROOT / "app/cerebrum_product_kernel/precedence_ladder.v1.json"

CERTIFIED = "certified"
DOCUMENTS = "documents"
FORMULAS = "formulas"
PROCEDURES = "procedures"
IMPROVISED = "improvised, no Store coverage"

LADDER: List[Dict[str, Any]] = [
    {"layer": 1, "name": CERTIFIED},
    {"layer": 2, "name": DOCUMENTS},
    {"layer": 3, "name": FORMULAS},
    {"layer": 4, "name": PROCEDURES},
]


def ladder() -> List[Dict[str, Any]]:
    try:
        doc = json.loads(LADDER_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return list(LADDER)
    layers = doc.get("layers") if isinstance(doc, dict) else None
    return layers if isinstance(layers, list) and layers else list(LADDER)


def label(layer: str = CERTIFIED) -> Dict[str, Any]:
    return {"authority": layer, "label": layer}


def divergences() -> List[Dict[str, Any]]:
    return []
