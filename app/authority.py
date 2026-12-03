"""Authority layers from ``precedence_ladder.v1.json``.

The winner is read from versioned data; the model never chooses it. Every
answer that carries a derived value also carries the layer it came from.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

LADDER_FILE = Path(__file__).resolve().parent / "cerebrum_product_kernel" / "precedence_ladder.v1.json"

DEFAULT_LAYERS: List[Dict[str, Any]] = [
    {"rank": 1, "id": "certified", "label": "layer 1: certified"},
    {"rank": 2, "id": "documents", "label": "layer 2: documents"},
    {"rank": 3, "id": "formulas", "label": "layer 3: formulas"},
    {"rank": 4, "id": "procedures", "label": "layer 4: procedures"},
]


def ladder() -> List[Dict[str, Any]]:
    try:
        data = json.loads(LADDER_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return list(DEFAULT_LAYERS)
    layers = data.get("layers") or data.get("order") or data.get("rank") or []
    out = []
    for index, item in enumerate(layers, start=1):
        if isinstance(item, str):
            out.append({"rank": index, "id": item, "label": "layer %d: %s" % (index, item)})
        elif isinstance(item, dict):
            ident = str(item.get("label") or item.get("id") or item.get("name") or "layer")
            rank = int(item.get("rank") or item.get("layer") or index)
            out.append({"rank": rank, "id": ident, "label": "layer %d: %s" % (rank, ident)})
    return out or list(DEFAULT_LAYERS)


def label_for(source: str) -> str:
    source = str(source or "").strip().lower()
    for layer in ladder():
        if layer["id"].lower() == source or source.startswith(layer["id"].lower()):
            return layer["label"]
    return "layer 4: procedures"


def winner(sources: List[str]) -> Optional[str]:
    """The highest-authority source present (lowest rank number)."""
    ranked = [(layer["rank"], layer["id"]) for layer in ladder()]
    present = [item for item in ranked if item[1].lower() in {str(s).lower() for s in sources}]
    if not present:
        return None
    return sorted(present)[0][1]


def divergence(claims: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Records where two layers disagree, so the answer can show both."""
    seen: Dict[str, Any] = {}
    out = []
    for claim in claims or []:
        key = str(claim.get("field") or "")
        value = claim.get("value")
        if key in seen and seen[key] != value:
            out.append({"field": key, "values": [seen[key], value]})
        else:
            seen[key] = value
    return out
