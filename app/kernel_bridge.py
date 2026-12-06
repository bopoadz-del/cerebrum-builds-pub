"""Bridge from the kernel ActionSpec runtime to a capability handler."""

from __future__ import annotations

import importlib
import re
from typing import Any, Dict

from app.cerebrum_product_kernel.contract.models import (
    ActionContext,
    ActionOutcome,
    ActionSpec,
    ActionStatus,
)


async def _execute_capability(context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or "")
    if not capability_id:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="invalid_input",
            error_message="capability_id is required",
        )
    payload = {k: v for k, v in arguments.items() if k != "capability_id"}
    try:
        module = importlib.import_module("app.actions." + capability_id.replace("-", "_"))
        result = module.handle(payload)
    except Exception as exc:
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="handler_failed",
            error_message=f"{type(exc).__name__}: {exc}",
        )
    if not isinstance(result, dict):
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="handler_failed",
            error_message="handler returned a non-mapping",
        )
    if result.get("ok") is False:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code=str(result.get("error_kind") or "refused"),
            error_message=str(result.get("error") or "refused"),
        )
    return ActionOutcome.success({"capability_id": capability_id, "result": result})


def spec_for(capability_id: str) -> ActionSpec:
    action_name = "execute_" + re.sub(r"[^a-z0-9_]+", "_", str(capability_id).lower())
    return ActionSpec(
        action_id=f"product.{action_name}",
        domain="product",
        name="execute",
        description=f"Execute capability {capability_id}",
        input_schema={"type": "object", "properties": {}, "required": []},
        output_schema={},
        required_context=[],
        permissions=["product.process"],
        read_only=False,
        handler=_execute_capability,
    )
