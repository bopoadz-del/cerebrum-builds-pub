"""Construction Commercial Management Platform.

The package registers the product's capability contract with the kernel's
domain-acceptance bridge once, so ``execute_action`` can perform the named
outcomes against the same models and store the HTTP surface uses.
"""

from __future__ import annotations


def _register_kernel_defaults() -> None:
    try:
        from app import domain_ops
        from app.models import CAPABILITY_IDS, MODELS, entity_of, fields_for

        domain_ops.SPECS = {
            capability_id: {
                "entity": entity_of(capability_id),
                "fields": fields_for(capability_id),
            }
            for capability_id in MODELS
        }
        if CAPABILITY_IDS:
            domain_ops.DEFAULT_CAPABILITY = CAPABILITY_IDS[0]
            domain_ops.DEFAULT_ENTITY = entity_of(CAPABILITY_IDS[0])
            domain_ops.SAMPLE = domain_ops.sample_payload(CAPABILITY_IDS[0])
    except Exception:  # registration must never block importing the product
        pass


_register_kernel_defaults()
