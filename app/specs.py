"""Register the product capability specs on the domain kernel bridge."""

from __future__ import annotations

import typing
from typing import Any, Dict

from app.models import MODELS

_TYPE_NAMES = {str: "str", float: "float", int: "int", bool: "bool"}


def _field(name: str, annotation: Any, constraints: Dict[str, Any] | None) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "name": name,
        "type": _TYPE_NAMES.get(annotation, "str"),
        "required": False,
    }
    if constraints:
        entry.update(constraints)
    return entry


def build() -> Dict[str, Dict[str, Any]]:
    specs: Dict[str, Dict[str, Any]] = {}
    for cap, cls in MODELS.items():
        hints = typing.get_type_hints(cls)
        constraints = getattr(cls, "CONSTRAINTS", {}) or {}
        fields = [
            _field(name, hints.get(name, str), constraints.get(name))
            for name in getattr(cls, "FIELDS", []) or []
        ]
        if fields:
            fields[0]["required"] = True
        specs[cap] = {"entity": getattr(cls, "ENTITY", cap), "fields": fields}
    return specs


def install() -> None:
    try:
        from app import domain_ops
    except Exception:
        return
    if not domain_ops.SPECS:
        domain_ops.SPECS.update(build())
    if not domain_ops.DEFAULT_CAPABILITY:
        domain_ops.DEFAULT_CAPABILITY = "payment_certificate_lifecycle"
        domain_ops.DEFAULT_ENTITY = "payment_certificate_lifecycle"
