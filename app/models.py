"""Declared records for the Stock List capabilities.

Every capability in this product owns one entity, and the entity name is the
capability id (the stem of its handler module under app/actions/). The single
user works in one tenant; the column still exists so the Factory's tenancy
contract is honoured on every row.

The classes are dataclasses so the Factory's payload builder reads a real
default for each required field rather than inventing one from the type.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar, Dict, List, Optional


class _Record:
    """Shared record helpers: FIELDS, CONSTRAINTS, from_dict/to_dict."""

    ENTITY: ClassVar[str] = ""
    FIELDS: ClassVar[List[str]] = []
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {}
    id: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "_Record":
        values = dict(data or {})
        return cls(**{k: v for k, v in values.items() if k in cls.FIELDS or k == "id"})

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id}
        for name in self.FIELDS:
            out[name] = getattr(self, name, None)
        return out


@dataclass
class AddStockItem(_Record):
    """An item the shop keeps on its shelf."""

    ENTITY: ClassVar[str] = "add_stock_item"
    FIELDS: ClassVar[List[str]] = ["name", "quantity", "reorder_level"]
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {
        "name": {"required": True, "type": "str", "max_length": 120},
        "quantity": {"required": True, "type": "int", "min": 0, "max": 1000000000},
        "reorder_level": {"required": True, "type": "int", "min": 0, "max": 1000000000},
    }

    name: str = None
    quantity: int = 1
    reorder_level: int = 1
    id: Optional[int] = None


@dataclass
class UpdateItemQuantity(_Record):
    """A recorded quantity change for an item the shop already lists."""

    ENTITY: ClassVar[str] = "update_item_quantity"
    FIELDS: ClassVar[List[str]] = ["name", "quantity"]
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {
        "name": {"required": True, "type": "str", "max_length": 120},
        "quantity": {"required": True, "type": "int", "min": 0, "max": 1000000000},
    }

    name: str = None
    quantity: int = 1
    id: Optional[int] = None


@dataclass
class LowStockList(_Record):
    """One evaluation of the shelf against each item's own reorder level."""

    ENTITY: ClassVar[str] = "low_stock_list"
    FIELDS: ClassVar[List[str]] = ["as_of", "max_items"]
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {
        "as_of": {"required": False, "type": "str", "format": "datetime", "max_length": 64},
        "max_items": {"required": False, "type": "int", "min": 1},
    }

    as_of: str = None
    max_items: int = 1
    id: Optional[int] = None


@dataclass
class LocalStockStore(_Record):
    """A snapshot written to the shop's own machine through local_drive."""

    ENTITY: ClassVar[str] = "local_stock_store"
    FIELDS: ClassVar[List[str]] = ["name", "quantity", "reorder_level"]
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {
        "name": {"required": True, "type": "str", "max_length": 120},
        "quantity": {"required": True, "type": "int", "min": 0, "max": 1000000000},
        "reorder_level": {"required": True, "type": "int", "min": 0, "max": 1000000000},
    }

    name: str = None
    quantity: int = 1
    reorder_level: int = 1
    id: Optional[int] = None


@dataclass
class Audit(_Record):
    """A governance event recorded through the Store's audit block."""

    ENTITY: ClassVar[str] = "audit"
    FIELDS: ClassVar[List[str]] = ["action", "event", "resource_type", "details"]
    CONSTRAINTS: ClassVar[Dict[str, Dict[str, Any]]] = {
        "action": {
            "required": True,
            "type": "str",
            "allowed_values": [
                "log",
                "query",
                "export",
                "verify_chain",
                "get_stats",
                "tamper_check",
            ],
        },
        "event": {"required": True, "type": "str", "max_length": 255},
        "resource_type": {"required": False, "type": "str", "max_length": 128},
        "details": {"required": False, "type": "str", "max_length": 4000},
    }

    action: str = "log"
    event: str = None
    resource_type: str = None
    details: str = None
    id: Optional[int] = None


MODELS: Dict[str, type] = {
    "add_stock_item": AddStockItem,
    "update_item_quantity": UpdateItemQuantity,
    "low_stock_list": LowStockList,
    "local_stock_store": LocalStockStore,
    "audit": Audit,
}
