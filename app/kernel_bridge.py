"""Kernel bridge: a capability's ActionSpec for queued processing."""

from __future__ import annotations

from typing import Any, Dict

from app.cerebrum_product_kernel.contract.models import (
    ActionContext,
    ActionOutcome,
    ActionSpec,
)
from app.models import MODELS


async def _run_capability(context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    return ActionOutcome.success({"processed": True, "arguments": dict(arguments or {})})


def spec_for(capability_id: str) -> ActionSpec:
    capability = str(capability_id or "")
    cls = MODELS.get(capability)
    fields = list(getattr(cls, "FIELDS", []) or []) if cls is not None else []
    properties: Dict[str, Any] = {}
    for name in fields:
        rules = (getattr(cls, "CONSTRAINTS", {}) or {}).get(name, {})
        prop: Dict[str, Any] = {"type": "string"}
        if rules.get("allowed_values"):
            prop["enum"] = list(rules["allowed_values"])
        properties[name] = prop
    return ActionSpec(
        action_id="product.execute",
        domain="product",
        name="execute",
        description="Process one %s queue item" % capability,
        input_schema={"type": "object", "properties": properties, "required": []},
        output_schema={"type": "object"},
        required_context=["tenant_id"],
        permissions=["product.process"],
        read_only=False,
        handler=_run_capability,
    )
