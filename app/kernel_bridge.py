"""Bridge a capability's action handler into a kernel ActionSpec."""

from __future__ import annotations

import importlib
from typing import Any, Dict

from app.cerebrum_product_kernel.contract.models import ActionOutcome, ActionSpec


async def _run(_context, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or "")
    module = importlib.import_module("app.actions." + capability_id.replace("-", "_"))
    outcome = module.handle(dict(arguments))
    if outcome.get("ok") is True:
        return ActionOutcome.success(outcome)
    return ActionOutcome(
        status="validation_error",
        error_code="capability_refused",
        error_message=str(outcome.get("error") or "capability refused"),
        output=outcome,
    )


def spec_for(capability_id: str) -> ActionSpec:
    return ActionSpec(
        action_id="product.process",
        domain="product",
        name="process",
        description="Run capability %s" % capability_id,
        input_schema={"type": "object", "properties": {"capability_id": {"type": "string"}}},
        output_schema={},
        required_context=[],
        permissions=["product.process"],
        read_only=False,
        handler=_run,
    )
