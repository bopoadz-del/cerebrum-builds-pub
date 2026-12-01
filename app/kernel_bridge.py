"""Bridge a queued capability payload into the generic action runtime."""

from __future__ import annotations

import importlib
from typing import Any, Dict

from app.cerebrum_product_kernel.contract.models import (
    ActionOutcome,
    ActionSpec,
)


async def _run_capability(_context, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or "")
    module = importlib.import_module(
        "app.actions." + capability_id.replace("-", "_")
    )
    payload = {k: v for k, v in arguments.items() if k != "capability_id"}
    result = module.handle(payload)
    if not isinstance(result, dict) or result.get("ok") is False:
        return ActionOutcome(
            status="validation_error",
            error_code="capability_refused",
            error_message=str((result or {}).get("error") or "capability refused"),
            output={"result": result},
        )
    return ActionOutcome.success({"result": result})


def spec_for(capability_id: str) -> ActionSpec:
    return ActionSpec(
        action_id="product.process_item",
        domain="product",
        name="process",
        description=f"Process one queued {capability_id} item",
        input_schema={},
        output_schema={},
        required_context=[],
        permissions=[],
        read_only=False,
        handler=_run_capability,
    )
