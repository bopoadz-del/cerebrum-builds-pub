"""Four-layer authority precedence, as versioned data.

The model is never asked to choose a winner. ``resolve`` returns the winner
plus every divergence record, and the label tells an operator which layer
(certified > documents > formulas > procedures) answered.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from app.cerebrum_product_kernel.precedence import (
    LAYER_LABELS,
    PRECEDENCE_VERSION,
    LayerObject,
    PrecedenceError,
    PrecedenceVerdict,
    load_ladder,
    resolve_precedence,
)

__all__ = [
    "LAYER_LABELS",
    "PRECEDENCE_VERSION",
    "LayerObject",
    "PrecedenceError",
    "PrecedenceVerdict",
    "ladder",
    "resolve",
    "label_for",
]


def ladder() -> Dict[int, int]:
    return load_ladder()


def resolve(objects: Sequence[LayerObject], rank: Optional[Dict[int, int]] = None) -> Dict[str, Any]:
    verdict = resolve_precedence(objects, rank or ladder())
    return verdict.to_dict()


def label_for(layer: int) -> str:
    return LAYER_LABELS.get(int(layer), "unknown")
