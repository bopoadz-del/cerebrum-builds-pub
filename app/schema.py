"""The product's tables and unique indexes, made once on the store it is given."""

from __future__ import annotations

TABLES: dict[str, dict] = {}


def _table(name, columns, unique=None):
    TABLES[name] = {"columns": columns, "unique": unique}


MONEY = {"type": "decimal", "places": 2}

_table("shops", {
    "shop_id": {"type": "text", "key": True},
    "name": {"type": "text", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text", "required": True},
})

_table("staff", {
    "staff_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "user_id": {"type": "text", "required": True},
    "name": {"type": "text", "required": True},
    "email": {"type": "text", "required": True},
    "role": {"type": "text", "required": True},
    "state": {"type": "text", "required": True},
    "is_installation_admin": {"type": "boolean", "required": True},
    "active": {"type": "boolean", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text"},
    "closed_at": {"type": "datetime"},
    "closed_by": {"type": "text"},
    "close_reason": {"type": "text"},
}, unique=[["shop_id", "user_id"]])

_table("customers", {
    "customer_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "name": {"type": "text", "required": True},
    "phone": {"type": "text", "required": True},
    "email": {"type": "text"},
    "state": {"type": "text", "required": True},
    "id_photo_file_id": {"type": "text"},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text", "required": True},
    "updated_at": {"type": "datetime", "required": True},
    "removed_at": {"type": "datetime"},
    "removed_by": {"type": "text"},
})

_table("files", {
    "file_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "owner_type": {"type": "text", "required": True},
    "owner_id": {"type": "text"},
    "filename": {"type": "text", "required": True},
    "detected_kind": {"type": "text", "required": True},
    "safe_to_display": {"type": "boolean", "required": True},
    "size": {"type": "integer", "required": True},
    "sha256": {"type": "text", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text", "required": True},
})

_table("tools", {
    "tool_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "number": {"type": "text", "required": True},
    "daily_price": MONEY | {"required": True},
    "deposit": MONEY | {"required": True},
    "photo_file_id": {"type": "text"},
    "state": {"type": "text", "required": True},
    "open_repair_id": {"type": "text"},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text", "required": True},
    "updated_at": {"type": "datetime", "required": True},
    "removed_at": {"type": "datetime"},
    "removed_by": {"type": "text"},
}, unique=[["shop_id", "number"]])

_table("price_history", {
    "shop_id": {"type": "text", "required": True},
    "tool_id": {"type": "text", "required": True},
    "old_number": {"type": "text", "required": True},
    "new_number": {"type": "text", "required": True},
    "old_daily_price": MONEY | {"required": True},
    "new_daily_price": MONEY | {"required": True},
    "old_deposit": MONEY | {"required": True},
    "new_deposit": MONEY | {"required": True},
    "reason": {"type": "text", "required": True},
    "changed_by": {"type": "text", "required": True},
    "changed_at": {"type": "datetime", "required": True},
})

_table("bookings", {
    "booking_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "tool_id": {"type": "text", "required": True},
    "customer_id": {"type": "text", "required": True},
    "from_date": {"type": "date", "required": True},
    "to_date": {"type": "date", "required": True},
    "daily_price": MONEY | {"required": True},
    "deposit": MONEY | {"required": True},
    "hire_charge": MONEY | {"required": True},
    "state": {"type": "text", "required": True},
    "deposit_state": {"type": "text", "required": True},
    "handed_out_at": {"type": "datetime"},
    "handed_out_by": {"type": "text"},
    "hand_out_condition": {"type": "text"},
    "hand_out_photo_ids": {"type": "json"},
    "returned_on": {"type": "date"},
    "return_condition": {"type": "text"},
    "return_photo_ids": {"type": "json"},
    "returned_recorded_by": {"type": "text"},
    "returned_recorded_at": {"type": "datetime"},
    "late_days": {"type": "integer"},
    "late_fee_amount": MONEY,
    "late_fee_state": {"type": "text", "required": True},
    "waiver_reason": {"type": "text"},
    "waived_by": {"type": "text"},
    "waived_at": {"type": "datetime"},
    "damage_total": MONEY,
    "deposit_applied": MONEY,
    "deposit_returned": MONEY,
    "shortfall_owed": MONEY,
    "shortfall_state": {"type": "text", "required": True},
    "hire_gst": MONEY,
    "late_fee_gst": MONEY,
    "damage_gst": MONEY,
    "total_gst": MONEY,
    "agreement_document_id": {"type": "text"},
    "receipt_document_id": {"type": "text"},
    "created_at": {"type": "datetime", "required": True},
    "created_by": {"type": "text", "required": True},
    "updated_at": {"type": "datetime", "required": True},
    "cancelled_at": {"type": "datetime"},
    "cancelled_by": {"type": "text"},
    "closed_at": {"type": "datetime"},
    "closed_by": {"type": "text"},
})

_table("booking_days", {
    "shop_id": {"type": "text", "required": True},
    "tool_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "day": {"type": "date", "required": True},
}, unique=[["shop_id", "tool_id", "day"]])

_table("deposits", {
    "deposit_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "amount": MONEY | {"required": True},
    "state": {"type": "text", "required": True},
    "taken_by": {"type": "text", "required": True},
    "taken_at": {"type": "datetime", "required": True},
    "refunded_at": {"type": "datetime"},
}, unique=[["booking_id"]])

_table("returns", {
    "return_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "returned_on": {"type": "date", "required": True},
    "condition": {"type": "text", "required": True},
    "photo_ids": {"type": "json", "required": True},
    "recorded_by": {"type": "text", "required": True},
    "recorded_at": {"type": "datetime", "required": True},
}, unique=[["booking_id"]])

_table("late_fees", {
    "late_fee_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "late_days": {"type": "integer", "required": True},
    "daily_price": MONEY | {"required": True},
    "amount": MONEY | {"required": True},
    "state": {"type": "text", "required": True},
    "waived_by": {"type": "text"},
    "waived_at": {"type": "datetime"},
    "waiver_reason": {"type": "text"},
    "created_at": {"type": "datetime", "required": True},
}, unique=[["booking_id"]])

_table("damage_charges", {
    "damage_charge_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "description": {"type": "text", "required": True},
    "cost": MONEY | {"required": True},
    "approved_cost": MONEY,
    "photo_file_id": {"type": "text", "required": True},
    "state": {"type": "text", "required": True},
    "created_by": {"type": "text", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "decided_by": {"type": "text"},
    "decided_at": {"type": "datetime"},
    "reject_reason": {"type": "text"},
    "withdraw_reason": {"type": "text"},
    "gate_request_id": {"type": "text"},
    "updated_at": {"type": "datetime", "required": True},
})

_table("repairs", {
    "repair_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "tool_id": {"type": "text", "required": True},
    "reason": {"type": "text", "required": True},
    "started_on": {"type": "date", "required": True},
    "state": {"type": "text", "required": True},
    "opened_by": {"type": "text", "required": True},
    "opened_at": {"type": "datetime", "required": True},
    "closed_on": {"type": "date"},
    "closed_by": {"type": "text"},
    "closed_at": {"type": "datetime"},
    "note": {"type": "text"},
})

_table("settlements", {
    "settlement_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "hire_charge": MONEY | {"required": True},
    "hire_gst": MONEY | {"required": True},
    "late_fee": MONEY | {"required": True},
    "late_fee_gst": MONEY | {"required": True},
    "damage_total": MONEY | {"required": True},
    "damage_gst": MONEY | {"required": True},
    "total_gst": MONEY | {"required": True},
    "deposit_taken": MONEY | {"required": True},
    "deposit_applied": MONEY | {"required": True},
    "deposit_returned": MONEY | {"required": True},
    "shortfall_owed": MONEY | {"required": True},
    "shortfall_state": {"type": "text", "required": True},
    "created_by": {"type": "text", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "updated_at": {"type": "datetime", "required": True},
}, unique=[["booking_id"]])

_table("shortfalls", {
    "shortfall_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text", "required": True},
    "customer_id": {"type": "text", "required": True},
    "amount": MONEY | {"required": True},
    "state": {"type": "text", "required": True},
    "reason": {"type": "text"},
    "recorded_by": {"type": "text"},
    "recorded_at": {"type": "datetime"},
}, unique=[["booking_id"]])

_table("documents", {
    "document_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "booking_id": {"type": "text"},
    "document_type": {"type": "text", "required": True},
    "version": {"type": "integer", "required": True},
    "file_id": {"type": "text", "required": True},
    "file_name": {"type": "text", "required": True},
    "sha256": {"type": "text", "required": True},
    "size": {"type": "integer", "required": True},
    "superseded": {"type": "boolean", "required": True},
    "cancelled": {"type": "boolean", "required": True},
    "created_by": {"type": "text", "required": True},
    "created_at": {"type": "datetime", "required": True},
    "correction_id": {"type": "text"},
})

_table("corrections", {
    "correction_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "entity_type": {"type": "text", "required": True},
    "entity_id": {"type": "text", "required": True},
    "booking_id": {"type": "text"},
    "field_name": {"type": "text", "required": True},
    "old_value": {"type": "text"},
    "new_value": {"type": "text"},
    "old_file_id": {"type": "text"},
    "new_file_id": {"type": "text"},
    "reason": {"type": "text", "required": True},
    "corrected_by": {"type": "text", "required": True},
    "corrected_at": {"type": "datetime", "required": True},
    "audit_entry_id": {"type": "text"},
})

_table("notification_log", {
    "notice_id": {"type": "text", "unique": True, "required": True},
    "shop_id": {"type": "text", "required": True},
    "recipient": {"type": "text", "required": True},
    "kind": {"type": "text", "required": True},
    "subject": {"type": "text", "required": True},
    "message": {"type": "text", "required": True},
    "state": {"type": "text", "required": True},
    "block_notice_id": {"type": "text"},
    "created_at": {"type": "datetime", "required": True},
    "sent_at": {"type": "datetime"},
    "error": {"type": "text"},
    "attempts": {"type": "integer", "required": True},
})


def ensure(database) -> None:
    """Make every table the product keeps; a table already there with the same columns is left as it is."""
    for name, spec in TABLES.items():
        database.create_table(name, spec["columns"], unique=spec["unique"])
