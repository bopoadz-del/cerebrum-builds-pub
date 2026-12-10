"""Runtime compatibility for vendored blocks whose optional imports are absent.

The vendored knowledge block imports ``vendor.cerebrum.core.vector_store``,
which the vendored core does not ship (pgvector is a deploy-time service,
not part of this offline image).  We register a module under that name whose
search answers an empty corpus; the platform's own grounded retrieval in
app.retrieval performs the document search, so nothing is fabricated here.
"""

from __future__ import annotations

import sys
import types
from typing import Any, Dict, List


async def search_vectors(project_id: str, query: str, top_k: int = 5,
                         threshold: float = 0.3) -> List[Dict[str, Any]]:
    """The off-image corpus is empty until a vector store is deployed."""
    return []


def install() -> None:
    name = "vendor.cerebrum.core.vector_store"
    if name in sys.modules:
        return
    module = types.ModuleType(name)
    module.search_vectors = search_vectors  # type: ignore[attr-defined]
    sys.modules[name] = module
    try:
        import vendor.cerebrum.core as core

        setattr(core, "vector_store", module)
    except Exception:  # noqa: BLE001 -- the sys.modules entry is what import uses
        pass
