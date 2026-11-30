"""Kernel job roster and product inventory answered over HTTP."""

from __future__ import annotations

from app.models import MODELS

JOBS = [
    {"kernel": "COLLECTOR", "title": "Binding surveyor", "mandate": "Inventory the Store blocks a product needs.", "http_routes": ["/v1/catalog"], "agent": "collector"},
    {"kernel": "CLONER", "title": "Block stocker", "mandate": "Pin and stock the verified blocks beside the product.", "http_routes": ["/v1/inventory"], "agent": "cloner"},
    {"kernel": "WRITER", "title": "Platform manufacturer", "mandate": "Author the platform's capabilities and handlers.", "http_routes": ["/v1/capabilities"], "agent": "writer"},
    {"kernel": "TESTER", "title": "Acceptance inspector", "mandate": "Grade the booted product against its acceptance floor.", "http_routes": ["/v1/gates"], "agent": "tester"},
    {"kernel": "STORE_MANAGER", "title": "Store registrar", "mandate": "Record provenance and the pilot package.", "http_routes": ["/v1/provenance"], "agent": "store_manager"},
]

CAPABILITIES = [
    {"id": cap, "entity": getattr(cls, "ENTITY", cap), "fields": list(cls.FIELDS)}
    for cap, cls in MODELS.items()
]


def capability_items():
    items = []
    for cap, cls in MODELS.items():
        fields = []
        for name in cls.FIELDS:
            rule = dict(cls.CONSTRAINTS.get(name, {}))
            fields.append({
                "name": name,
                "type": rule.get("type", "str"),
                "required": bool(rule.get("required")),
                "allowed_values": rule.get("allowed_values", []),
                "format": rule.get("format"),
            })
        items.append({
            "id": cap,
            "capability_id": cap,
            "name": cap.replace("_", " ").title(),
            "entity": getattr(cls, "ENTITY", cap),
            "fields": fields,
            "input_schema": {
                "type": "object",
                "properties": {f["name"]: {"type": "string"} for f in fields},
                "required": [f["name"] for f in fields if f["required"]],
            },
        })
    return items
