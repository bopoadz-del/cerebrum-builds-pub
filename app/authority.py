"""Authority layers (precedence.v1) and the labels answers carry.

Layers: 1 certified > 2 documents > 3 formulas > 4 procedures. An answer's
label names the layer its value came from, so an operator can see where it
was sourced.
"""

from __future__ import annotations

from typing import Dict, List

LAYERS: List[Dict[str, object]] = [
    {"rank": 1, "id": "certified", "label": "1 certified"},
    {"rank": 2, "id": "documents", "label": "2 documents"},
    {"rank": 3, "id": "formulas", "label": "3 formulas"},
    {"rank": 4, "id": "procedures", "label": "4 procedures"},
]

_BY_ID = {str(layer["id"]): layer for layer in LAYERS}


def layer(layer_id: str) -> Dict[str, object]:
    return _BY_ID.get(str(layer_id), _BY_ID["documents"])


def label_for(layer_id: str) -> str:
    return str(layer(layer_id)["label"])


def divergence(existing: str, incoming: str) -> Dict[str, object]:
    """Record which layer wins when two layers disagree."""
    a, b = layer(existing), layer(incoming)
    winner = a if int(a["rank"]) <= int(b["rank"]) else b
    return {"existing": a["id"], "incoming": b["id"], "winner": winner["id"],
            "label": winner["label"]}
