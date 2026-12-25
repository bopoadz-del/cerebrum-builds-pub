"""Excel/CSV imports: mappings, file deduplication, refused rows, corrections, budget versions."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app import schema
from app.errors import ApiError, as_decimal, as_whole, decimal_text, require_file, text_value
from app.money import parse_period
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.adapters import budget_adapter, money_records_adapter as mr


def create_mapping(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    fields = ["name", "source", "building_column", "cost_code_column", "period_column", "amount_column", "currency_column", "idempotency_key"]
    for f in fields:
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    name = text_value(data, "name")
    source = text_value(data, "source")
    columns = {f: text_value(data, f) for f in ("building_column", "cost_code_column", "period_column", "amount_column", "currency_column")}
    key = text_value(data, "idempotency_key")

    def fn(conn):
        mid = db.new_id("map")
        conn.execute(schema.import_mappings.insert().values(
            id=mid, tenant_id=tenant, name=name, source=source,
            columns_json=db.json_dumps(columns), created_at=db.now_iso(), created_by=user["id"],
        ))
        return {"mapping_id": mid, "name": name, "source": source, "message": "import mapping saved"}

    resp, created = db.idempotent_tx(tenant, "POST /imports/mappings", key, fn)
    if created:
        log_event(tenant, user["id"], "import_mapping.create", "cost_import", resp["mapping_id"], after=resp, category="create")
    return resp


def list_mappings(conn, tenant_id: str) -> list[dict[str, Any]]:
    rows = db.rows(conn.execute(schema.import_mappings.select().where(schema.import_mappings.c.tenant_id == tenant_id).order_by(schema.import_mappings.c.created_at)))
    return [
        {
            "mapping_id": r["id"], "id": r["id"], "name": r["name"], "source": r["source"],
            "columns": db.json_loads(r["columns_json"], {}), "created_at": r["created_at"],
        }
        for r in rows
    ]


def list_batches(conn, tenant_id: str) -> list[dict[str, Any]]:
    rows = db.rows(
        conn.execute(
            schema.import_batches.select()
            .where(schema.import_batches.c.tenant_id == tenant_id)
            .order_by(schema.import_batches.c.created_at.desc())
        )
    )
    out = []
    for r in rows:
        refused = db.json_loads(r.get("refused_rows_json"), []) or []
        left_out = db.json_loads(r.get("rows_left_out_json"), []) or []
        out.append({
            "id": r["id"], "batch_id": r["id"], "kind": r["kind"], "source": r.get("source"),
            "filename": r.get("filename"), "accepted_rows": int(r.get("accepted_rows") or 0),
            "refused_rows": refused, "rows_left_out": left_out,
            "budget_id": r.get("budget_id"), "created_at": r.get("created_at"),
        })
    return out


def _mapping(conn, tenant_id: str, mapping_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.import_mappings.select().where(schema.import_mappings.c.tenant_id == tenant_id, schema.import_mappings.c.id == mapping_id)))
    if row is None:
        raise ApiError(404, "import mapping not found")
    return row


def _file_and_columns(user: dict[str, Any], data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], str, str]:
    tenant = user["tenant_id"]
    source = text_value(data, "source")
    if not source:
        raise ApiError(422, "source is required", field="source")
    if "idempotency_key" not in data or not str(data.get("idempotency_key") or "").strip():
        raise ApiError(422, "idempotency_key is required", field="idempotency_key")
    file_data = require_file(data, "file")
    mapping_id = text_value(data, "mapping_id")
    mapping_columns = None
    if mapping_id:
        with db.connect() as conn:
            mapping = _mapping(conn, tenant, mapping_id)
            mapping_columns = db.json_loads(mapping["columns_json"], {})
    columns = mr.columns_from_request(data, mapping_columns)
    return file_data, columns, source, text_value(data, "idempotency_key") or ""


def _existing_batch(conn, tenant_id: str, kind: str, sha256: str) -> dict[str, Any] | None:
    return db.first(
        conn.execute(
            schema.import_batches.select().where(
                schema.import_batches.c.tenant_id == tenant_id,
                schema.import_batches.c.kind == kind,
                schema.import_batches.c.sha256 == sha256,
            )
        )
    )


def _cost_reply_from_batch(conn, batch: dict[str, Any], duplicate_file: bool) -> dict[str, Any]:
    return {
        "batch_id": batch["id"],
        "accepted_rows": int(batch["accepted_rows"]),
        "refused_rows": db.json_loads(batch["refused_rows_json"], []),
        "rows_left_out": db.json_loads(batch["rows_left_out_json"], []),
        "duplicate_file": bool(duplicate_file),
        "message": "this file was already imported for this customer" if duplicate_file else "cost rows imported",
    }


def _budget_reply_from_batch(conn, batch: dict[str, Any], duplicate_file: bool) -> dict[str, Any]:
    budget = db.first(conn.execute(schema.budget_meta.select().where(schema.budget_meta.c.tenant_id == batch["tenant_id"], schema.budget_meta.c.id == batch.get("budget_id"))))
    return {
        "budget_id": batch.get("budget_id"),
        "version": int(budget["version"]) if budget else 0,
        "accepted_rows": int(batch["accepted_rows"]),
        "refused_rows": db.json_loads(batch["refused_rows_json"], []),
        "rows_left_out": db.json_loads(batch["rows_left_out_json"], []),
        "duplicate_file": bool(duplicate_file),
        "message": "this file was already imported for this customer" if duplicate_file else "budget rows imported",
    }


def import_costs(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    file_data, columns, source, key = _file_and_columns(user, data)
    content = file_data["content"]
    filename = file_data["filename"]
    import hashlib
    sha = hashlib.sha256(content).hexdigest()
    mapping_id = text_value(data, "mapping_id")

    def fn(conn):
        existing = _existing_batch(conn, tenant, "cost", sha)
        if existing:
            return _cost_reply_from_batch(conn, existing, True)
        parsed = mr.parse_rows(content, filename, columns)
        batch_id = db.new_id("batch")
        buildings = {b["code"]: b for b in db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant)))}
        now = db.now_iso()
        for row in parsed["accepted"]:
            b = buildings.get(row["building_code"])
            conn.execute(schema.cost_entries.insert().values(
                id=db.new_id("cost"), tenant_id=tenant, batch_id=batch_id,
                row_number=row["row_number"], building_code=row["building_code"],
                building_id=b["id"] if b else None, cost_code=row["cost_code"],
                period=row["period"], amount=row["amount"], currency=row["currency"],
                active=True, created_at=now, updated_at=now,
            ))
        batch = {
            "id": batch_id, "tenant_id": tenant, "kind": "cost", "source": source,
            "filename": filename, "sha256": sha, "mapping_id": mapping_id,
            "columns_json": db.json_dumps(columns), "idempotency_key": key,
            "accepted_rows": parsed["accepted_rows"],
            "refused_rows_json": db.json_dumps(parsed["refused_rows"]),
            "rows_left_out_json": db.json_dumps(parsed["rows_left_out"]),
            "budget_id": None, "created_at": now, "created_by": user["id"],
        }
        conn.execute(schema.import_batches.insert().values(**batch))
        return {
            "batch_id": batch_id, "accepted_rows": parsed["accepted_rows"],
            "refused_rows": parsed["refused_rows"], "rows_left_out": parsed["rows_left_out"],
            "duplicate_file": False, "message": "cost rows imported; refused rows are named and were not stored",
        }

    resp, created = db.idempotent_tx(tenant, "POST /imports/costs", key, fn)
    if created and not resp.get("duplicate_file"):
        log_event(
            tenant, user["id"], "cost_import.create", "cost_import", resp["batch_id"],
            after={"accepted_rows": resp["accepted_rows"], "refused_rows": len(resp["refused_rows"]), "rows_left_out": len(resp["rows_left_out"]), "source": source, "sha256": sha},
            category="create",
        )
    return resp


def import_budgets(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    file_data, columns, source, key = _file_and_columns(user, data)
    content = file_data["content"]
    filename = file_data["filename"]
    import hashlib
    sha = hashlib.sha256(content).hexdigest()
    mapping_id = text_value(data, "mapping_id")

    def fn(conn):
        existing = _existing_batch(conn, tenant, "budget", sha)
        if existing:
            return _budget_reply_from_batch(conn, existing, True)
        parsed = mr.parse_rows(content, filename, columns)
        batch_id = db.new_id("budget")
        buildings = {b["code"]: b for b in db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant)))}
        lines = []
        for row in parsed["accepted"]:
            b = buildings.get(row["building_code"])
            lines.append({**row, "building_id": b["id"] if b else None})
        budget = budget_adapter.create_budget(
            conn, tenant, source=source, filename=filename, sha256=sha,
            batch_id=batch_id, drafter_id=user["id"], lines=lines, budget_id=batch_id,
        )
        now = db.now_iso()
        batch = {
            "id": batch_id, "tenant_id": tenant, "kind": "budget", "source": source,
            "filename": filename, "sha256": sha, "mapping_id": mapping_id,
            "columns_json": db.json_dumps(columns), "idempotency_key": key,
            "accepted_rows": parsed["accepted_rows"],
            "refused_rows_json": db.json_dumps(parsed["refused_rows"]),
            "rows_left_out_json": db.json_dumps(parsed["rows_left_out"]),
            "budget_id": budget["id"], "created_at": now, "created_by": user["id"],
        }
        conn.execute(schema.import_batches.insert().values(**batch))
        return {
            "budget_id": budget["id"], "version": int(budget["version"]),
            "accepted_rows": parsed["accepted_rows"], "refused_rows": parsed["refused_rows"],
            "rows_left_out": parsed["rows_left_out"], "duplicate_file": False,
            "message": "budget rows imported as a draft version",
        }

    resp, created = db.idempotent_tx(tenant, "POST /imports/budgets", key, fn)
    if created and not resp.get("duplicate_file"):
        log_event(
            tenant, user["id"], "budget_import.create", "budget_import", resp["budget_id"],
            after={"budget_id": resp["budget_id"], "version": resp["version"], "accepted_rows": resp["accepted_rows"], "refused_rows": len(resp["refused_rows"]), "rows_left_out": len(resp["rows_left_out"]), "sha256": sha},
            category="create",
        )
        log_event(
            tenant, user["id"], "budget.import", "budget", resp["budget_id"],
            after={"version": resp["version"], "status": "draft", "source": source},
            category="create",
        )
    return resp


def correct_import(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    for f in ("batch_id", "row_number", "field_name", "new_value", "reason"):
        if f not in data or data.get(f) is None or (isinstance(data.get(f), str) and not str(data.get(f)).strip()):
            raise ApiError(422, f"{f} is required", field=f)
    batch_id = text_value(data, "batch_id")
    row_number = as_whole(data.get("row_number"), "row_number", minimum=1)
    field = text_value(data, "field_name")
    allowed = ["building_code", "cost_code", "period", "amount", "currency"]
    if field not in allowed:
        raise ApiError(422, f"field_name must be one of: {', '.join(allowed)}", field="field_name")
    reason = text_value(data, "reason")
    raw = data.get("new_value")
    new_value: Any
    if field in ("building_code", "cost_code"):
        new_value = str(raw).strip()
        if not new_value:
            raise ApiError(422, "new_value is required", field="new_value")
    elif field == "period":
        parse_period(str(raw).strip())
        new_value = str(raw).strip()
    elif field == "amount":
        new_value = decimal_text(as_decimal(raw, "new_value", places=2, minimum=Decimal("0")))
    else:
        new_value = str(raw).strip().upper()
        if len(new_value) != 3 or not new_value.isalpha():
            raise ApiError(422, "new_value must be a three-letter currency code", field="new_value")
    with db.transaction() as conn:
        batch = db.first(conn.execute(schema.import_batches.select().where(schema.import_batches.c.tenant_id == tenant, schema.import_batches.c.id == batch_id)))
        if batch is None:
            raise ApiError(404, "import batch not found")
        if batch["kind"] == "cost":
            table = schema.cost_entries
            row = db.first(conn.execute(table.select().where(table.c.tenant_id == tenant, table.c.batch_id == batch_id, table.c.row_number == row_number)))
        else:
            table = schema.budget_lines
            budget_id_for_batch = batch.get("budget_id") or batch_id
            row = db.first(conn.execute(table.select().where(table.c.tenant_id == tenant, table.c.budget_id == budget_id_for_batch, table.c.row_number == row_number)))
        if row is None:
            raise ApiError(404, "imported row not found")
        old_value = row.get(field)
        values: dict[str, Any] = {field: new_value, "updated_at": db.now_iso()}
        if field == "building_code":
            b = db.first(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant, schema.buildings.c.code == new_value)))
            values["building_id"] = b["id"] if b else None
        conn.execute(table.update().where(table.c.id == row["id"]).values(**values))
        if batch["kind"] == "budget":
            budget_row = budget_adapter.get_budget(conn, tenant, batch.get("budget_id") or batch_id)
            if budget_row and budget_row.get("status") == "locked":
                conn.execute(
                    schema.budget_meta.update()
                    .where(schema.budget_meta.c.id == budget_row["id"])
                    .values(status="draft", approver_id=None, approval_note="approval no longer holds after correction; lock again", locked_at=None)
                )
        correction_id = db.new_id("corr")
        resource_type = "cost_import" if batch["kind"] == "cost" else "budget_import"
        conn.execute(schema.correction_versions.insert().values(
            id=correction_id, tenant_id=tenant, resource_type=resource_type, resource_id=batch_id,
            field_name=f"row_{row_number}.{field}", old_value=str(old_value if old_value is not None else ""),
            new_value=str(new_value), reason=reason, corrected_by=user["id"], corrected_at=db.now_iso(),
        ))
    log_event(
        tenant, user["id"], f"{resource_type}.correction", resource_type, batch_id,
        before={"row_number": row_number, field: old_value}, after={"row_number": row_number, field: new_value},
        reason=reason, category="correction",
    )
    return {
        "correction_id": correction_id, "batch_id": batch_id, "row_number": row_number,
        "field_name": field, "old_value": str(old_value if old_value is not None else ""),
        "new_value": str(new_value), "message": "imported row corrected; totals are recomputed from the corrected value",
    }
