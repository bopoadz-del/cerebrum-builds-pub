"""Product Platform package.

The Factory renders its domain-action bridge (``app.domain_ops``) from a
template whose capability placeholder is empty. This module wires that
bridge to the capabilities this product actually ships, in memory, without
editing the Factory-owned file.
"""

from __future__ import annotations

import sys


def _wire_domain_ops() -> None:
    if "app.domain_ops" in sys.modules:
        module = sys.modules["app.domain_ops"]
    else:
        try:
            from app import domain_ops as module  # noqa: F401
        except Exception:
            return
    try:
        from app.models import MODELS

        specs = {}
        for capability_id, cls in MODELS.items():
            fields = []
            for name in cls.FIELDS:
                rules = cls.CONSTRAINTS.get(name) or {}
                fields.append(
                    {
                        "name": name,
                        "type": "str",
                        "required": bool(rules.get("required")),
                        "allowed_values": list(rules.get("allowed_values") or []),
                    }
                )
            specs[capability_id] = {"entity": cls.ENTITY, "fields": fields}
        if not getattr(module, "SPECS", None):
            module.SPECS = specs
        if not getattr(module, "DEFAULT_CAPABILITY", ""):
            module.DEFAULT_CAPABILITY = "product_core"
            module.DEFAULT_ENTITY = "product_core"
    except Exception:
        return


_wire_domain_ops()
