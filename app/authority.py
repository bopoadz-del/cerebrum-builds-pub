"""Answer authority layers (precedence.v1), loaded as versioned data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LADDER_PATH = Path(__file__).resolve().parent / "cerebrum_product_kernel" / "precedence_ladder.v1.json"


def ladder() -> dict[str, Any]:
    try:
        return json.loads(LADDER_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"layers": [], "version": "precedence.v1"}


def label(layer: str) -> dict[str, str]:
    """A per-answer authority label: which layer the answer came from."""
    return {"authority": layer, "ladder": str(ladder().get("version") or "precedence.v1")}


def certified() -> dict[str, str]:
    return label("certified")


def formula(name: str) -> dict[str, str]:
    return {"authority": "formulas", "formula": name}


def improvised(name: str) -> dict[str, str]:
    return {"authority": "improvised, no Store coverage", "formula": name}
