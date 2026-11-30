"""Bridge from a capability id to the kernel ActionSpec that persists it.

``_handle_process`` claims a queue item and re-runs the capability as the
tenant that enqueued it. The spec is the same ``product.create`` contract
the HTTP path uses, bound to one capability so a queued item can only ever
write its own entity.
"""

from __future__ import annotations

import copy
from typing import Dict

from app.cerebrum_product_kernel.contract.models import ActionSpec
from app.domain_ops import SPECS, _handle_create, spec_for_op


class UnknownCapability(KeyError):
    """Raised when a queue item names a capability the product lacks."""


def _bound_handler(capability_id: str):
    async def handler(context, arguments: Dict[str, object]):
        payload = dict(arguments or {})
        payload.setdefault("capability_id", capability_id)
        return await _handle_create(context, payload)

    return handler


def spec_for(capability_id: str) -> ActionSpec:
    """Return the create spec for ``capability_id``, bound to that entity."""
    resolved = str(capability_id or "")
    if resolved not in SPECS:
        raise UnknownCapability(f"unknown capability_id: {resolved}")
    base = spec_for_op("create", resolved)
    # The bound spec already knows which capability it writes, so the
    # queued payload only carries that capability's own fields.
    schema = copy.deepcopy(base.input_schema)
    schema.pop("capability_id", None)
    schema["required"] = [name for name in schema.get("required", [])
                          if name not in ("capability_id", "id", "q", "payload")]
    return base.model_copy(
        update={
            "action_id": f"product.create_{resolved}",
            "description": f"S12 create for {resolved}",
            "input_schema": schema,
            "handler": _bound_handler(resolved),
        }
    )
