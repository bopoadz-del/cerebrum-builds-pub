"""Bridge from a capability id to the S12 kernel action specification.

The domain-outcome kernel (app.domain_ops) needs an ActionSpec per capability;
it asks here rather than inventing a second contract. Processing a queued item
runs as the queue worker, which holds the process permission plus the write
permission the create action itself requires.
"""

from __future__ import annotations


def spec_for(capability_id: str):
    from app.domain_ops import PROCESS_PERMISSION, spec_for_op

    spec = spec_for_op("create", capability_id)
    permissions = list(spec.permissions or [])
    if PROCESS_PERMISSION not in permissions:
        permissions.append(PROCESS_PERMISSION)
    return spec.model_copy(update={"permissions": permissions})
