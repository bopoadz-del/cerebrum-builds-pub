"""Authority labels and the precedence ladder (versioned data)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

_LADDER = Path(__file__).resolve().parents[1] / "app" / "cerebrum_product_kernel" / "precedence_ladder.v1.json"


def ladder() -> List[Dict[str, Any]]:
    try:
        raw = json.loads(_LADDER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    layers = raw.get("layers") if isinstance(raw, dict) else None
    if isinstance(layers, list) and layers:
        return layers
    return [
        {"rank": 1, "name": "certified"},
        {"rank": 2, "name": "documents"},
        {"rank": 3, "name": "formulas"},
        {"rank": 4, "name": "procedures"},
    ]


def label_for(rank: int) -> str:
    for layer in ladder():
        if int(layer.get("rank", 0)) == int(rank):
            return str(layer.get("name") or "documents")
    return "documents"


def strongest(labels: List[str]) -> str:
    order = {str(layer.get("name")): int(layer.get("rank", 99)) for layer in ladder()}
    return min(labels, key=lambda name: order.get(name, 99)) if labels else "documents"
