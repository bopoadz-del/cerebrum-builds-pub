"""Authority labels for answers this platform returns.

Layers are data (precedence.v1): 1 certified > 2 documents > 3 formulas >
4 procedures. Stock List records come from the shop's own single user, so
their answers carry the procedure layer explicitly; an operator can always
see which layer produced a figure.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

_LAYERS = [
    {"layer": 1, "name": "certified", "rank": 1},
    {"layer": 2, "name": "documents", "rank": 2},
    {"layer": 3, "name": "formulas", "rank": 3},
    {"layer": 4, "name": "procedures", "rank": 4},
]


def _ladder_path() -> Path:
    return Path(__file__).resolve().parent / "cerebrum_product_kernel" / "precedence_ladder.v1.json"


def layers() -> List[Dict[str, Any]]:
    path = _ladder_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return list(_LAYERS)
    if isinstance(data, list) and data and isinstance(data[0], dict) and "layer" in data[0]:
        return data
    if isinstance(data, dict):
        rows = data.get("layers") or data.get("precedence") or data.get("rank")
        if isinstance(rows, list) and rows:
            return rows
    return list(_LAYERS)


def label(layer: int = 4, source: str = "stock list") -> Dict[str, Any]:
    rank = None
    for row in layers():
        if str(row.get("layer")) == str(layer) or str(row.get("name")) == str(layer):
            rank = row
            break
    name = (rank or {}).get("name") or {1: "certified", 2: "documents", 3: "formulas", 4: "procedures"}.get(layer, "procedures")
    return {
        "layer": layer,
        "layer_name": name,
        "source": source,
        "authority": "layer %s: %s" % (layer, name),
    }


def highest(candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not candidates:
        return None
    return sorted(candidates, key=lambda row: int(row.get("layer") or 9))[0]
