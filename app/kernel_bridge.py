"""Bridge a capability handler into the domain kernel's ActionSpec."""

from __future__ import annotations

import importlib
from typing import Any, Dict

from app import store
from app.cerebrum_product_kernel.contract.models import ActionContext, ActionOutcome, ActionSpec, ActionStatus


async def _run_capability(context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or "")
    module = importlib.import_module("app.actions." + capability_id)
    outcome = module.handle(arguments)
    if isinstance(outcome, dict) and outcome.get("ok") is False:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="refused",
            error_message=str(outcome.get("error") or "refused"),
        )
    stored = store.save(capability_id, arguments, tenant_id=context.tenant_id)
    return ActionOutcome.success({"stored": stored})


def spec_for(capability_id: str) -> ActionSpec:
    return ActionSpec(
        action_id="product.process",
        domain="product",
        name=capability_id,
        description="Process one %s record" % capability_id,
        permissions=["product.process"],
        handler=_run_capability,
    )
