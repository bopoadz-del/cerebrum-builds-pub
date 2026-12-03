"""Bridge from capability models to kernel ActionSpecs.

The kernel executes actions; the product keeps its capability contract in
``app.models`` and its handlers in ``app.actions``. This module is the one
place those two meet, used by the domain-acceptance path.
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, Optional

from app.cerebrum_product_kernel.contract.models import ActionContext, ActionOutcome, ActionSpec
from app.models import MODELS, entity_of, fields_for

_SPECS: Dict[str, ActionSpec] = {}


def _handler_for(capability_id: str):
    module = importlib.import_module("app.actions." + capability_id.replace("-", "_"))

    async def _run(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
        payload = {key: value for key, value in dict(arguments or {}).items() if key != "capability_id"}
        result = module.handle(payload)
        if not isinstance(result, dict) or result.get("ok") is False:
            return ActionOutcome.refused(str((result or {}).get("error") or "capability refused"))
        return ActionOutcome.success(result.get("record") or result)

    return _run


def spec_for(capability_id: str) -> ActionSpec:
    capability_id = capability_id or ""
    if capability_id in _SPECS:
        return _SPECS[capability_id]
    if capability_id not in MODELS:
        raise ValueError("unknown capability_id: %s" % capability_id)
    properties = {}
    required = []
    for field in fields_for(capability_id):
        name = field["name"]
        prop = {"type": "string"}
        if field.get("allowed_values"):
            prop["enum"] = list(field["allowed_values"])
        if field.get("type") in ("int", "integer", "quantity", "count"):
            prop["type"] = "integer"
        elif field.get("type") in ("float", "number", "money"):
            prop["type"] = "number"
        elif field.get("type") in ("bool", "boolean"):
            prop["type"] = "boolean"
        properties[name] = prop
        if field.get("required"):
            required.append(name)
    spec = ActionSpec(
        action_id="product." + capability_id.replace("-", "_"),
        domain="product",
        name=capability_id,
        description="Kernel action for %s" % entity_of(capability_id),
        input_schema={"type": "object", "properties": properties, "required": required},
        output_schema={},
        required_context=[],
        permissions=["product.write"],
        read_only=False,
        handler=_handler_for(capability_id),
    )
    _SPECS[capability_id] = spec
    return spec
