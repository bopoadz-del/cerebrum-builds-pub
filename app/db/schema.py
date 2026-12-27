"""Product tables made lazily for the current DATA_DIR/DATABASE_URL through the database block."""

from __future__ import annotations

import threading

from app.config import settings
from app.core.errors import unavailable
from app.integrations import database_adapter

_NUMBER = {"type": "decimal", "digits": 12, "places": 4, "required": True}

TABLES: dict[str, dict[str, dict]] = {
    "pours": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "reference": {"type": "text", "required": True},
        "element": {"type": "text", "required": True},
        "location": {"type": "text", "required": True},
        "mix": {"type": "text", "required": True},
        "planned_date": {"type": "date", "required": True},
        "stage": {"type": "text", "required": True},
        "created_by": {"type": "text", "required": True},
        "created_at": {"type": "datetime", "required": True},
        "updated_at": {"type": "datetime", "required": True},
        "placed_at": {"type": "datetime"},
        "placed_by": {"type": "text"},
        "curing_started_at": {"type": "datetime"},
        "called_off_reason": {"type": "text"},
        "called_off_by": {"type": "text"},
        "called_off_at": {"type": "datetime"},
        "closed_at": {"type": "datetime"},
        "closed_by": {"type": "text"},
    },
    "inspections": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "pour_id": {"type": "text", "required": True},
        "element": {"type": "text", "required": True},
        "stage": {"type": "text", "required": True},
        "status": {"type": "text", "required": True},
        "raised_by": {"type": "text", "required": True},
        "raised_at": {"type": "datetime", "required": True},
        "decided_by": {"type": "text"},
        "decided_at": {"type": "datetime"},
        "decision_reason": {"type": "text"},
        "approval_valid": {"type": "boolean", "required": True},
        "same_person_decision": {"type": "boolean", "required": True},
        "updated_at": {"type": "datetime", "required": True},
    },
    "temperature_readings": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "pour_id": {"type": "text", "required": True},
        "taken_at": {"type": "datetime", "required": True},
        "point": {"type": "text", "required": True},
        "concrete_temp_c": dict(_NUMBER),
        "ambient_temp_c": dict(_NUMBER),
        "recorded_by": {"type": "text", "required": True},
        "recorded_at": {"type": "datetime", "required": True},
        "updated_at": {"type": "datetime", "required": True},
    },
    "removal_requests": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "pour_id": {"type": "text", "required": True},
        "element": {"type": "text", "required": True},
        "reason": {"type": "text", "required": True},
        "status": {"type": "text", "required": True},
        "requested_by": {"type": "text", "required": True},
        "requested_at": {"type": "datetime", "required": True},
        "decided_by": {"type": "text"},
        "decided_at": {"type": "datetime"},
        "decision_reason": {"type": "text"},
        "approval_valid": {"type": "boolean", "required": True},
        "same_person_decision": {"type": "boolean", "required": True},
        "removed_at": {"type": "datetime"},
        "removed_by": {"type": "text"},
        "updated_at": {"type": "datetime", "required": True},
    },
    "cylinder_sets": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "pour_id": {"type": "text", "required": True},
        "cylinder_count": {"type": "integer", "required": True},
        "cast_date": {"type": "date", "required": True},
        "required_strength_mpa": dict(_NUMBER),
        "break_ages_days": {"type": "json", "required": True},
        "status": {"type": "text", "required": True},
        "created_by": {"type": "text", "required": True},
        "created_at": {"type": "datetime", "required": True},
        "updated_at": {"type": "datetime", "required": True},
    },
    "cylinders": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "set_id": {"type": "text", "required": True},
        "cylinder_number": {"type": "integer", "required": True},
        "status": {"type": "text", "required": True},
        "not_tested_reason": {"type": "text"},
        "not_tested_by": {"type": "text"},
        "not_tested_at": {"type": "datetime"},
        "created_at": {"type": "datetime", "required": True},
        "updated_at": {"type": "datetime", "required": True},
    },
    "cylinder_breaks": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "set_id": {"type": "text", "required": True},
        "cylinder_id": {"type": "text", "required": True},
        "cylinder_number": {"type": "integer", "required": True},
        "strength_mpa": dict(_NUMBER),
        "break_date": {"type": "date", "required": True},
        "recorded_by": {"type": "text", "required": True},
        "recorded_at": {"type": "datetime", "required": True},
        "active": {"type": "boolean", "required": True},
        "replaced_break_id": {"type": "text"},
        "replaced_by_break_id": {"type": "text"},
        "is_correction": {"type": "boolean", "required": True},
        "updated_at": {"type": "datetime", "required": True},
    },
    "non_conformances": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "pour_id": {"type": "text", "required": True},
        "requirement": {"type": "text", "required": True},
        "kind": {"type": "text", "required": True},
        "status": {"type": "text", "required": True},
        "raised_by": {"type": "text", "required": True},
        "raised_at": {"type": "datetime", "required": True},
        "source_inspection_id": {"type": "text"},
        "source_break_id": {"type": "text"},
        "corrective_action": {"type": "text"},
        "decision_reason": {"type": "text"},
        "decided_by": {"type": "text"},
        "decided_at": {"type": "datetime"},
        "same_person_decision": {"type": "boolean", "required": True},
        "approval_valid": {"type": "boolean", "required": True},
        "photo_file_id": {"type": "text"},
        "photo_hash": {"type": "text"},
        "photo_filename": {"type": "text"},
        "photo_owner": {"type": "text"},
        "photo_uploaded_at": {"type": "datetime"},
        "photo_content_type": {"type": "text"},
        "updated_at": {"type": "datetime", "required": True},
    },
    "history": {
        "id": {"type": "text", "key": True},
        "customer_id": {"type": "text", "required": True},
        "record_type": {"type": "text", "required": True},
        "record_id": {"type": "text", "required": True},
        "action_type": {"type": "text", "required": True},
        "field": {"type": "text", "required": True},
        "old_value": {"type": "text"},
        "new_value": {"type": "text"},
        "reason": {"type": "text"},
        "changed_by": {"type": "text", "required": True},
        "changed_at": {"type": "datetime", "required": True},
    },
}

UNIQUE: dict[str, list[list[str]]] = {
    "pours": [["customer_id", "reference"]],
    "temperature_readings": [["customer_id", "pour_id", "taken_at", "point"]],
    "cylinders": [["set_id", "cylinder_number"]],
}

_LOCK = threading.Lock()
_READY: set[str] = set()


def ensure_schema() -> None:
    """Create the product tables for the current store once; a new DATA_DIR reinitializes its own store."""
    url = settings.database_url()
    if not url:
        raise unavailable("DATA_DIR or DATABASE_URL is not set")
    if url in _READY:
        return
    with _LOCK:
        if url in _READY:
            return
        db = database_adapter.open_database()
        try:
            for table, columns in TABLES.items():
                db.create_table(table, columns, UNIQUE.get(table))
        except Exception as exc:  # noqa: BLE001 - any store or schema error is answered as unavailable
            raise unavailable(f"The product store could not be prepared: {exc}") from exc
        finally:
            db.close()
        _READY.add(url)
