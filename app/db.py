"""Adapter over the database block: product schema, tenant-scoped rows and one-step transactions.

Every table has a tenant_id column. A TenantDB is the database held to one tenant with the
block's own ``only(tenant_id=...)`` so every read, write, count and delete is scoped and
every inserted row is stamped, and the tenant always comes from the signed-in caller.

Rule checks and the write that rests on them run in one block transaction: of two callers
that arrive together one is done and the other is told how the record stands now.
"""

from __future__ import annotations

import hashlib
import json
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from factory_stamped import store_blocks

from . import config
from .errors import ProductError, conflict, unavailable

_dbm = store_blocks
_database_module = store_blocks.load("database")
Database = _database_module.Database
DatabaseError = _database_module.DatabaseError
Refused = _database_module.Refused
TryAgain = _database_module.TryAgain

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {"url": None, "db": None, "ready": False}


TEXT = "text"
INT = "integer"
BOOL = "boolean"


def dec(places: int = 2) -> dict[str, Any]:
    return {"type": "decimal", "places": places}


def _defined_tables() -> list[tuple[str, dict[str, Any], list[list[str]]]]:
    tables: list[tuple[str, dict[str, Any], list[list[str]]]] = []

    tables.append(("machines", {
        "tenant_id": TEXT, "fleet_ref": TEXT, "machine_class": TEXT, "size_tonnes": dec(2),
        "hour_meter": dec(3), "home_yard": TEXT, "status": TEXT, "retired_at": TEXT,
        "retired_reason": TEXT, "deleted": BOOL, "deleted_at": TEXT, "created_by": TEXT,
        "created_at": TEXT, "updated_at": TEXT,
    }, [["tenant_id", "fleet_ref"]]))

    tables.append(("locations", {
        "tenant_id": TEXT, "machine_id": INT, "location_type": TEXT, "site_name": TEXT,
        "note": TEXT, "set_by": TEXT, "recorded_at": TEXT, "created_at": TEXT,
    }, []))

    tables.append(("maintenance_schedules", {
        "tenant_id": TEXT, "machine_id": INT, "machine_class": TEXT, "interval_hours": dec(2),
        "interval_days": INT, "last_service_date": TEXT, "last_service_hour_meter": dec(3),
        "ended": BOOL, "ended_at": TEXT, "last_notice_key": TEXT, "created_by": TEXT,
        "created_at": TEXT, "updated_at": TEXT,
    }, []))

    tables.append(("maintenance_services", {
        "tenant_id": TEXT, "machine_id": INT, "schedule_id": INT, "service_date": TEXT,
        "meter_reading": dec(3), "note": TEXT, "recorded_by": TEXT, "recorded_at": TEXT,
        "created_at": TEXT,
    }, []))

    tables.append(("bookings", {
        "tenant_id": TEXT, "machine_id": INT, "renter_id": TEXT, "site_name": TEXT,
        "expected_return_at": TEXT, "status": TEXT, "checked_out_at": TEXT,
        "checkout_hour_meter": dec(3), "checked_in_at": TEXT, "checkin_hour_meter": dec(3),
        "damage_note": TEXT, "rental_hours": dec(2), "overdue_notified_at": TEXT,
        "cancelled_at": TEXT, "cancel_reason": TEXT, "closed_at": TEXT, "close_reason": TEXT,
        "contract_id": INT, "created_by": TEXT, "created_at": TEXT, "updated_at": TEXT,
    }, []))

    tables.append(("booking_disputes", {
        "tenant_id": TEXT, "booking_id": INT, "status": TEXT, "reason": TEXT,
        "raised_by": TEXT, "raised_by_role": TEXT, "raised_at": TEXT, "decision": TEXT,
        "decision_reason": TEXT, "decided_by": TEXT, "decided_by_role": TEXT,
        "decided_at": TEXT, "same_person_decided": BOOL, "credit_note_id": INT,
        "invoice_id": INT, "credit_amount": dec(2),
    }, []))

    tables.append(("rates", {
        "tenant_id": TEXT, "machine_class": TEXT, "hourly_rate": dec(2), "daily_rate": dec(2),
        "weekly_rate": dec(2), "effective_from": TEXT, "superseded_by": INT, "supersedes_id": INT,
        "reason": TEXT, "created_by": TEXT, "created_at": TEXT,
    }, [["tenant_id", "machine_class", "effective_from", "superseded_by"]]))

    tables.append(("contracts", {
        "tenant_id": TEXT, "contract_number": TEXT, "renter_id": TEXT, "machine_id": INT,
        "machine_class": TEXT, "status": TEXT, "version": INT, "proposed_by": TEXT,
        "proposed_by_role": TEXT, "accepted_version": INT, "accepted_at": TEXT,
        "refused_at": TEXT, "refusal_reason": TEXT, "withdrawn_at": TEXT,
        "withdraw_reason": TEXT, "closed_at": TEXT, "close_reason": TEXT,
        "acceptance_required": BOOL, "rate_basis": TEXT, "hourly_rate": dec(2),
        "daily_rate": dec(2), "weekly_rate": dec(2), "rate_effective_from": TEXT,
        "rate_id": INT, "rate_source": TEXT, "hire_start": TEXT, "hire_end": TEXT,
        "site_name": TEXT, "terms": TEXT, "created_by": TEXT, "created_at": TEXT,
        "updated_at": TEXT,
    }, [["tenant_id", "contract_number"]]))

    tables.append(("contract_versions", {
        "tenant_id": TEXT, "contract_id": INT, "version": INT, "proposed_by": TEXT,
        "proposed_by_role": TEXT, "created_at": TEXT, "rate_basis": TEXT,
        "hourly_rate": dec(2), "daily_rate": dec(2), "weekly_rate": dec(2),
        "rate_effective_from": TEXT, "rate_id": INT, "hire_start": TEXT, "hire_end": TEXT,
        "site_name": TEXT, "terms": TEXT, "decision": TEXT, "reason": TEXT,
    }, []))

    tables.append(("invoices", {
        "tenant_id": TEXT, "invoice_number": TEXT, "booking_id": INT, "renter_id": TEXT,
        "machine_id": INT, "contract_id": INT, "rate_basis": TEXT, "rate_source": TEXT,
        "line_description": TEXT, "line_quantity": dec(4), "line_unit_rate": dec(2),
        "hire_subtotal": dec(2), "gst_amount": dec(2), "total_amount": dec(2),
        "issue_date": TEXT, "status": TEXT, "issued_at": TEXT, "cancelled_at": TEXT,
        "cancel_reason": TEXT, "cancel_credit_note_id": INT, "created_by": TEXT,
        "created_at": TEXT, "updated_at": TEXT,
    }, [["tenant_id", "invoice_number"]]))

    tables.append(("invoice_lines", {
        "tenant_id": TEXT, "invoice_id": INT, "description": TEXT, "line_quantity": dec(4),
        "unit_rate": dec(2), "rate_basis": TEXT, "line_subtotal": dec(2), "created_at": TEXT,
    }, []))

    tables.append(("credit_notes", {
        "tenant_id": TEXT, "invoice_id": INT, "credit_number": TEXT, "subtotal": dec(2),
        "gst_amount": dec(2), "total_amount": dec(2), "reason": TEXT, "source": TEXT,
        "created_by": TEXT, "created_at": TEXT,
    }, [["tenant_id", "credit_number"]]))

    tables.append(("payments", {
        "tenant_id": TEXT, "invoice_id": INT, "payment_date": TEXT, "amount": dec(2),
        "method": TEXT, "reference": TEXT, "recorded_by": TEXT, "recorded_at": TEXT,
        "created_at": TEXT, "updated_at": TEXT,
    }, [["tenant_id", "invoice_id", "reference"]]))

    tables.append(("refunds", {
        "tenant_id": TEXT, "invoice_id": INT, "credit_note_id": INT, "refund_date": TEXT,
        "amount": dec(2), "method": TEXT, "reference": TEXT, "recorded_by": TEXT,
        "recorded_at": TEXT,
    }, []))

    tables.append(("customer_contacts", {
        "tenant_id": TEXT, "user_id": TEXT, "email": TEXT, "name": TEXT, "company_name": TEXT,
        "phone": TEXT, "address": TEXT, "role": TEXT, "created_at": TEXT, "updated_at": TEXT,
    }, [["tenant_id", "user_id"]]))

    tables.append(("business_profiles", {
        "tenant_id": TEXT, "company_name": TEXT, "abn": TEXT, "address": TEXT, "email": TEXT,
        "phone": TEXT, "updated_by": TEXT, "updated_at": TEXT,
    }, [["tenant_id"]]))

    tables.append(("record_versions", {
        "tenant_id": TEXT, "resource_type": TEXT, "resource_id": TEXT, "version": INT,
        "action": TEXT, "changed_by": TEXT, "changed_at": TEXT, "old_value": TEXT,
        "new_value": TEXT, "reason": TEXT, "field_name": TEXT,
    }, []))

    tables.append(("corrections", {
        "tenant_id": TEXT, "resource_type": TEXT, "resource_id": TEXT, "field_name": TEXT,
        "old_value": TEXT, "new_value": TEXT, "reason": TEXT, "corrected_by": TEXT,
        "corrected_at": TEXT, "version": INT, "extra": TEXT,
    }, []))

    tables.append(("idempotency_keys", {
        "tenant_id": TEXT, "key": TEXT, "route": TEXT, "resource_type": TEXT,
        "resource_id": TEXT, "created_at": TEXT,
    }, [["tenant_id", "key"]]))

    tables.append(("chat_index_state", {
        "tenant_id": TEXT, "user_id": TEXT, "version": INT, "indexed_version": INT,
        "indexed_count": INT, "updated_at": TEXT,
    }, [["tenant_id", "user_id"]]))

    return tables


def _open_database() -> Database:
    url = config.database_url()
    with _LOCK:
        if _STATE["db"] is not None and _STATE["url"] == url and _STATE["ready"]:
            return _STATE["db"]
        if _STATE["db"] is not None and _STATE["url"] == url:
            db = _STATE["db"]
        else:
            try:
                if _STATE["db"] is not None:
                    _STATE["db"].close()
            except Exception:
                pass
            db = Database(url)
            _STATE.update({"url": url, "db": db, "ready": False})
    try:
        for name, columns, unique in _defined_tables():
            db.create_table(name, columns, unique=unique or None)
    except (DatabaseError, TryAgain) as exc:
        raise unavailable(f"the store is unavailable: {exc}") from exc
    except Refused as exc:
        raise unavailable(f"the store schema was refused: {exc}") from exc
    with _LOCK:
        _STATE["ready"] = True
    return db


def open_database_raw() -> Database:
    """The block's Database for the configured store, without making tables (health)."""
    url = config.database_url()
    with _LOCK:
        if _STATE["db"] is not None and _STATE["url"] == url:
            return _STATE["db"]
        if _STATE["db"] is not None and _STATE["url"] != url:
            # do not touch a store for another setting; open a fresh one for the check
            return Database(url)
        db = Database(url)
        _STATE.update({"url": url, "db": db, "ready": False})
        return db


class TenantDB:
    """The database held to one tenant's rows."""

    def __init__(self, db: Any, tenant_id: str) -> None:
        self.raw = db
        self.db = db.only(tenant_id=tenant_id)
        self.tenant_id = tenant_id

    def insert(self, table: str, values: dict[str, Any]) -> int:
        row = dict(values)
        row.setdefault("tenant_id", self.tenant_id)
        return int(self.db.insert(table, row))

    def read(
        self,
        table: str,
        where: dict[str, Any] | None = None,
        order: str | list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return self.db.read(table, where, order=order, limit=limit, offset=offset)

    def get(self, table: str, key: int) -> dict[str, Any] | None:
        rows = self.db.read(table, {"id": key})
        return rows[0] if rows else None

    def update(self, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        if not where:
            raise Refused("update needs a condition")
        return self.db.update(table, values, where)

    def update_id(self, table: str, key: int, values: dict[str, Any]) -> int:
        return self.update(table, values, {"id": key})

    def delete(self, table: str, where: dict[str, Any]) -> int:
        if not where:
            raise Refused("delete needs a condition")
        return self.db.delete(table, where)

    def count(self, table: str, where: dict[str, Any] | None = None) -> int:
        return self.db.count(table, where)

    def total(self, table: str, column: str, per: str, where: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self.db.total(table, column, per, where)

    # ---- history helpers used by write routes ----
    def add_version(
        self,
        resource_type: str,
        resource_id: Any,
        action: str,
        changed_by: str,
        changed_at: str,
        *,
        old_value: Any = None,
        new_value: Any = None,
        reason: str | None = None,
        field_name: str | None = None,
    ) -> int:
        rid = str(resource_id)
        version = self.count("record_versions", {"resource_type": resource_type, "resource_id": rid}) + 1
        self.insert("record_versions", {
            "resource_type": resource_type, "resource_id": rid, "version": version,
            "action": action, "changed_by": changed_by, "changed_at": changed_at,
            "old_value": _json_value(old_value), "new_value": _json_value(new_value),
            "reason": reason, "field_name": field_name,
        })
        return version

    def add_correction(
        self,
        resource_type: str,
        resource_id: Any,
        field_name: str,
        old_value: Any,
        new_value: Any,
        reason: str,
        corrected_by: str,
        corrected_at: str,
        version: int,
        extra: dict[str, Any] | None = None,
    ) -> int:
        return self.insert("corrections", {
            "resource_type": resource_type, "resource_id": str(resource_id),
            "field_name": field_name, "old_value": _json_value(old_value),
            "new_value": _json_value(new_value), "reason": reason,
            "corrected_by": corrected_by, "corrected_at": corrected_at,
            "version": version, "extra": _json_value(extra) if extra is not None else None,
        })

    def bump_chat_version(self, at: str) -> None:
        rows = self.db.read("chat_index_state", {"tenant_id": self.tenant_id})
        for row in rows:
            self.db.update("chat_index_state", {"version": int(row["version"] or 0) + 1},
                           {"id": row["id"], "tenant_id": self.tenant_id})

    # ---- idempotency ----
    def idempotent_hit(self, key: str) -> dict[str, Any] | None:
        rows = self.db.read("idempotency_keys", {"key": key})
        return rows[0] if rows else None

    def idempotent_save(self, key: str, route: str, resource_type: str, resource_id: Any, at: str) -> None:
        self.insert("idempotency_keys", {
            "key": key, "route": route, "resource_type": resource_type,
            "resource_id": str(resource_id), "created_at": at,
        })


def _json_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    from decimal import Decimal
    from datetime import date, datetime

    def default(obj: Any):
        if isinstance(obj, Decimal):
            return format(obj, "f")
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        return str(obj)

    return json.dumps(value, default=default, sort_keys=True)


def tenant_db(tenant_id: str) -> TenantDB:
    return TenantDB(_open_database(), tenant_id)


@contextmanager
def transaction(tenant_id: str) -> Iterator[TenantDB]:
    """One step of the store: every check and write through the TenantDB it gives commits together."""
    db = _open_database()
    try:
        with db.transaction() as t:
            yield TenantDB(t, tenant_id)
    except TryAgain as exc:
        raise unavailable(f"another change was in the way and nothing was saved: {exc}") from exc
    except DatabaseError as exc:
        raise unavailable(f"the store could not complete the transaction: {exc}") from exc
    except Refused as exc:
        # a constraint made by an outside writer, or a bad value for the block
        raise conflict(f"the store refused the change: {exc}") from exc


def idempotency_key(request: Any, route: str, tenant_id: str, user_id: str, body: dict[str, Any]) -> str:
    header = request.headers.get("Idempotency-Key") or request.headers.get("X-Idempotency-Key")
    if header and header.strip():
        return f"{route}:{header.strip()}"
    canonical = json.dumps({route: route, "tenant": tenant_id, "user": user_id, "body": body},
                           sort_keys=True, default=str, separators=(",", ":"))
    return f"{route}:auto:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def health() -> tuple[bool, str]:
    try:
        db = open_database_raw()
        answer = _database_module.act(db, "health")
        ok = bool(answer.get("healthy"))
        return ok, "ok" if ok else "unhealthy"
    except ProductError as exc:
        return False, exc.message
    except Exception as exc:  # unreachable / refused / malformed address
        return False, str(exc) or "unavailable"


# ---- helpers that work across tenants (used only for identity and the worker) ----
def any_owner_exists() -> bool:
    db = _open_database()
    return bool(db.read("customer_contacts", {"role": "owner"}, limit=1))


def contact_by_user(user_id: str) -> dict[str, Any] | None:
    db = _open_database()
    rows = db.read("customer_contacts", {"user_id": user_id}, limit=1)
    return rows[0] if rows else None


def contact_by_email(email: str) -> dict[str, Any] | None:
    db = _open_database()
    rows = db.read("customer_contacts", {"email": (email or "").strip().lower()}, limit=1)
    return rows[0] if rows else None


def tenant_ids() -> list[str]:
    db = _open_database()
    seen: list[str] = []
    for row in db.read("customer_contacts", order="tenant_id"):
        if row["tenant_id"] not in seen:
            seen.append(row["tenant_id"])
    return seen


def owner_contact(tenant_id: str) -> dict[str, Any] | None:
    rows = tenant_db(tenant_id).read("customer_contacts", {"role": "owner"}, limit=1)
    return rows[0] if rows else None
