"""Melbourne Construction Prototype package.

Registering the capability specs with the kernel's domain-ops contract here
means the kernel can perform its ten named outcomes for the product's
default capability without any import-order luck.
"""

from __future__ import annotations


def _register_domain_ops() -> None:
    from app import domain_ops
    from app.models import MODELS

    if domain_ops.SPECS:
        return
    for capability_id, cls in MODELS.items():
        constraints = getattr(cls, "CONSTRAINTS", {}) or {}
        fields = []
        for name in cls.FIELDS:
            rule = constraints.get(name) or {}
            field = {"name": name, "type": rule.get("type", "str")}
            for key in ("required", "allowed_values", "min", "max"):
                if key in rule:
                    field[key] = rule[key]
            fields.append(field)
        domain_ops.SPECS[capability_id] = {"entity": cls.ENTITY, "fields": fields}
    domain_ops.DEFAULT_CAPABILITY = "project_site_register"
    domain_ops.DEFAULT_ENTITY = "project_site_register"
    domain_ops.SAMPLE = domain_ops.sample_payload("project_site_register")


_register_domain_ops()
