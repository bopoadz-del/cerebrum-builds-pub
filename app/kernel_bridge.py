"""Bridge between the capability models and the kernel's ActionSpec contract.

``domain_ops`` performs the ten named domain outcomes through
``execute_action``; this module supplies the spec for a capability and can
register the product's capabilities with that generic S12 harness.
"""

from __future__ import annotations

import importlib
from typing import Any

from app.models import MODELS, model_for
from app.cerebrum_product_kernel.contract.models import (
    ActionContext,
    ActionOutcome,
    ActionSpec,
    ActionStatus,
)

DEFAULT_CAPABILITY = "program_kernel_track_schema"
PROCESS_PERMISSION = "product.process"


async def _invoke(_context: ActionContext, arguments: dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    module = importlib.import_module(f"app.actions.{capability_id}")
    payload = {k: v for k, v in arguments.items() if k not in ("capability_id", "idempotency_key")}
    outcome = module.handle(payload)
    if not isinstance(outcome, dict) or outcome.get("ok") is False:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="capability_refused",
            error_message=str((outcome or {}).get("error") or "capability refused"),
            output={"result": (outcome or {}).get("result")},
        )
    return ActionOutcome.success({"result": outcome.get("result")})


def model_fields_spec(capability_id: str) -> list[dict[str, Any]]:
    cls = model_for(capability_id)
    out: list[dict[str, Any]] = []
    for name in cls.FIELDS:
        rules = dict(cls.CONSTRAINTS.get(name) or {})
        entry: dict[str, Any] = {"name": name, "type": rules.pop("type", "str")}
        entry.update(rules)
        out.append(entry)
    return out


def spec_for(capability_id: str) -> ActionSpec:
    if capability_id not in MODELS:
        raise KeyError(f"unknown capability: {capability_id}")
    return ActionSpec(
        action_id=f"product.{capability_id}",
        domain="product",
        name=capability_id,
        description=f"Program capability {capability_id}",
        input_schema={
            "type": "object",
            "properties": {f["name"]: {"type": _json_type(f["type"])} for f in model_fields_spec(capability_id)},
        },
        output_schema={},
        required_context=[],
        permissions=[PROCESS_PERMISSION],
        read_only=False,
        handler=_invoke,
    )


def _json_type(kind: str) -> str:
    return {"int": "integer", "float": "number", "bool": "boolean"}.get(kind, "string")


def install_domain_ops() -> None:
    """Register this product's capabilities with the generic S12 harness.

    ``app/domain_ops.py`` is Factory-shaped and ships with an empty SPECS map;
    the writer's capabilities are what fill it. Idempotent.
    """
    try:
        from app import domain_ops
    except Exception:  # noqa: BLE001 - the harness is optional in isolation
        return
    if domain_ops.SPECS.get(DEFAULT_CAPABILITY):
        return
    for capability_id in MODELS:
        domain_ops.SPECS[capability_id] = {
            "entity": capability_id,
            "fields": model_fields_spec(capability_id),
        }
    domain_ops.DEFAULT_CAPABILITY = DEFAULT_CAPABILITY
    domain_ops.DEFAULT_ENTITY = DEFAULT_CAPABILITY
    domain_ops.SAMPLE = domain_ops.sample_payload(DEFAULT_CAPABILITY)
