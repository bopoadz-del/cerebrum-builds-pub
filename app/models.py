"""Capability models: the declared contract every route, handler and probe reads.

Each model carries ``ENTITY`` (the capability's own table), ``FIELDS`` (the
domain fields a caller may send), ``CONSTRAINTS`` (declared type/vocabulary/
required rules) and ``to_dict``/``from_dict``.  A model's ``to_dict`` always
exposes ``id`` (None until stored) plus every declared field.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any, Dict, List, Optional, Type



def _model_name(capability_id: str) -> str:
    return "".join(part.capitalize() for part in capability_id.split("_")) + "Model"


class _RecordMixin:
    """to_dict / from_dict over the declared field list, id always present."""

    ENTITY: str = ""
    FIELDS: List[str] = []
    CONSTRAINTS: Dict[str, Dict[str, Any]] = {}

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        raw = dataclasses.asdict(self)  # type: ignore[arg-type]
        data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        for name in self.FIELDS:
            value = data.get(name, getattr(self, name, None))
            if isinstance(value, (date,)):
                value = value.isoformat()
            out[name] = value
        out["id"] = data.get("id", getattr(self, "id", None))
        closed = data.get("closed_at")
        if closed is not None:
            out["closed_at"] = closed
        return out

    @classmethod
    def from_dict(cls, payload: Optional[Dict[str, Any]]):
        data = dict(payload or {})
        kwargs: Dict[str, Any] = {}
        for name in cls.FIELDS:
            if name in data:
                kwargs[name] = data[name]
        instance = cls(**kwargs)  # type: ignore[call-arg]
        if data.get("id") is not None:
            object.__setattr__(instance, "id", data.get("id"))
        return instance


def _build_model(capability_id: str, fields: Dict[str, Dict[str, Any]]):
    annotations: Dict[str, Any] = {}
    entries: List[Any] = [("id", Optional[int], dataclasses.field(default=None))]
    constraints: Dict[str, Dict[str, Any]] = {}
    for name, spec in fields.items():
        ftype = spec.get("type", str)
        annotations[name] = ftype
        entries.append((name, Optional[ftype], dataclasses.field(default=spec.get("default"))))
        rule: Dict[str, Any] = {"type": _type_name(ftype)}
        for key in ("required", "allowed_values", "format", "min", "max"):
            if key in spec:
                rule[key] = spec[key]
        constraints[name] = rule
    cls = dataclasses.make_dataclass(
        _model_name(capability_id),
        entries,
        bases=(_RecordMixin,),
        namespace={
            "ENTITY": capability_id,
            "FIELDS": list(fields.keys()),
            "CONSTRAINTS": constraints,
        },
    )
    return cls


def _type_name(ftype: Any) -> str:
    try:
        return {str: "str", int: "int", float: "float", bool: "bool",
                date: "date"}.get(ftype, getattr(ftype, "__name__", "str"))
    except Exception:  # noqa: BLE001
        return "str"

S = str
I = int
D = date

_DOMAIN_FIELDS: Dict[str, Dict[str, Dict[str, Any]]] = {
    "project_site_register": {
        "name": {"type": S, "required": True},
        "site_address": {"type": S, "required": True},
        "suburb": {"type": S, "required": True},
        "client": {"type": S, "required": True},
        "start_date": {"type": D, "required": True, "format": "date"},
        "stage": {"type": S, "required": True,
                  "allowed_values": ["planning", "design", "construction", "handover"]},
    },
    "defects_site_qa_log": {
        "description": {"type": S, "required": True},
        "trade": {"type": S,
                  "allowed_values": ["civil", "structural", "mechanical",
                                     "electrical", "hydraulic", "fire",
                                     "architectural"]},
        "level_or_grid": {"type": S},
        "priority": {"type": S,
                     "allowed_values": ["low", "medium", "high", "critical"]},
        "assignee": {"type": S},
        "photo": {"type": S},
        "status": {"type": S, "required": True,
                   "allowed_values": ["open", "in_progress", "closed"]},
        "close_out_note": {"type": S},
        "project": {"type": S},
    },
    "document_qa_grounded": {
        "question": {"type": S, "required": True},
        "project": {"type": S},
        "documents": {"type": S},
        "answer": {"type": S},
        "source_document": {"type": S},
        "source_page": {"type": I},
        "refused": {"type": bool},
    },
    "team_accounts_login": {
        "email": {"type": S, "required": True, "format": "email"},
        "password": {"type": S, "required": True},
        "role": {"type": S,
                 "allowed_values": ["site_supervisor", "project_manager"]},
        "organisation": {"type": S},
        "mode": {"type": S, "required": True,
                 "allowed_values": ["create_account", "login"]},
        "password_hash": {"type": S},
        "salt": {"type": S},
    },
    "change_audit_trail": {
        "actor": {"type": S, "required": True},
        "action": {"type": S, "required": True},
        "resource_type": {"type": S},
        "resource_id": {"type": S},
        "details": {"type": S},
    },
    "upload_file_storage": {
        "filename": {"type": S, "required": True},
        "content": {"type": S, "required": True},
        "content_type": {"type": S},
        "purpose": {"type": S},
        "file_id": {"type": S},
    },
    "simple_site_alerts": {
        "recipient": {"type": S, "required": True, "format": "email"},
        "subject": {"type": S, "required": True},
        "message": {"type": S, "required": True},
        "channel": {"type": S, "allowed_values": ["email", "notification", "mcp"]},
    },
    "billing": {
        "account_id": {"type": S, "required": True},
        "metric": {"type": S, "required": True},
        "quantity": {"type": I, "required": True, "min": 1, "default": 1},
        "plan": {"type": S},
    },
}

_BLOCK_CAPABILITIES = [
    "bim", "bim_extractor", "boq_processor", "code", "construction",
    "construction_advisor", "construction_v2", "dashboard", "drawing_qto",
    "email", "formula_executor", "historical_benchmark", "image",
    "jetson_gateway", "learning_engine", "microsoft_365", "ocr", "pdf",
    "primavera_parser", "project_reasoner", "recommendation_template",
    "smart_orchestrator", "spec_analyzer", "sympy_reasoning", "team",
    "local_drive",
]

for _cap in _BLOCK_CAPABILITIES:
    _DOMAIN_FIELDS.setdefault(_cap, {
        "title": {"type": S, "required": True},
        "description": {"type": S},
        "reference": {"type": S},
        "input": {"type": S},
    })

MODELS: Dict[str, Type[_RecordMixin]] = {
    cap: _build_model(cap, fields) for cap, fields in _DOMAIN_FIELDS.items()
}

ENTITIES: List[str] = [cls.ENTITY for cls in MODELS.values()]
