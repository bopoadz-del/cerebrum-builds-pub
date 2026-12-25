"""Spare parts in two stores: levels, issues, bounded returns, adjustments and one-shot low-stock notices."""
from __future__ import annotations

from typing import Any

from app import config, schema
from app.errors import ApiError, as_whole, text_value
from app.audit_helpers import log_event
from app.adapters import database_adapter as db
from app.adapters import stock_adapter
from app.services import alert_service


def _part(conn, tenant_id: str, part_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant_id, schema.parts.c.id == part_id)))
    if row is None:
        raise ApiError(404, "part not found")
    return row


def _store(conn, tenant_id: str, store_id: str) -> dict[str, Any]:
    row = db.first(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant_id, schema.stores.c.id == store_id)))
    if row is None:
        raise ApiError(404, "store not found")
    return row


def _level(conn, tenant_id: str, part_id: str, store_id: str) -> dict[str, Any] | None:
    return db.first(
        conn.execute(
            schema.stock_levels.select().where(
                schema.stock_levels.c.tenant_id == tenant_id,
                schema.stock_levels.c.part_id == part_id,
                schema.stock_levels.c.store_id == store_id,
            )
        )
    )


def _ensure_level(conn, tenant_id: str, part_id: str, store_id: str) -> dict[str, Any]:
    """Return the stock level row, opening one at zero when the part has never been stocked in this store."""
    level = _level(conn, tenant_id, part_id, store_id)
    if level is not None:
        return level
    now = db.now_iso()
    level_id = db.new_id("slevel")
    conn.execute(schema.stock_levels.insert().values(
        id=level_id, tenant_id=tenant_id, part_id=part_id, store_id=store_id,
        on_hand=0, reorder_point=0, safety_stock=0,
        last_count=None, current_count=None,
        last_movement_at=None, low_notified=False, created_at=now, updated_at=now,
    ))
    fresh = _level(conn, tenant_id, part_id, store_id)
    assert fresh is not None
    return fresh


def _low(level: dict[str, Any]) -> bool:
    on_hand = int(level["on_hand"])
    reorder = int(level["reorder_point"])
    safety = int(level["safety_stock"])
    return (reorder > 0 and on_hand <= reorder) or (safety > 0 and on_hand <= safety)


def _raise_low_stock_if_needed(conn, tenant_id: str, part: dict[str, Any], store: dict[str, Any], level: dict[str, Any]) -> dict[str, Any] | None:
    if not _low(level) or level.get("low_notified"):
        return None
    subject = f"Low stock: {part['name']} at {store['name']}"
    body = (
        f"Part {part['code']} - {part['name']} in store {store['code']} - {store['name']} is at "
        f"{level['on_hand']} {part['unit']} (reorder point {level['reorder_point']}, safety stock {level['safety_stock']}). "
        "This notice is raised once when the reorder point is crossed and again only after the part is replenished."
    )
    rows = alert_service.queue_to_office(conn, tenant_id, kind="low_stock", subject=subject, body=body)
    conn.execute(
        schema.stock_levels.update()
        .where(schema.stock_levels.c.id == level["id"])
        .values(low_notified=True, updated_at=db.now_iso())
    )
    return rows[0] if rows else {"status": "no_office_recipient"}


def _movement(conn, tenant_id: str, *, part_id: str, store_id: str, work_order_id: str | None, kind: str, quantity: int, reason: str | None, actor_id: str) -> dict[str, Any]:
    row = {
        "id": db.new_id("mov"),
        "tenant_id": tenant_id,
        "part_id": part_id,
        "store_id": store_id,
        "work_order_id": work_order_id,
        "kind": kind,
        "quantity": quantity,
        "reason": reason,
        "actor_id": actor_id,
        "created_at": db.now_iso(),
    }
    conn.execute(schema.stock_movements.insert().values(**row))
    return row


def create_part(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    code = (text_value(data, "code") or "").strip()
    name = (text_value(data, "name") or "").strip()
    unit = (text_value(data, "unit") or "").strip()
    if not code:
        raise ApiError(422, "code is required", field="code")
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not unit:
        raise ApiError(422, "unit is required", field="unit")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        existing = db.first(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant, schema.parts.c.code == code)))
        if existing:
            raise ApiError(422, "another part of this customer already has this code", field="code")
        part_id = db.new_id("part")
        now = db.now_iso()
        row = {"id": part_id, "tenant_id": tenant, "code": code, "name": name, "unit": unit, "active": True, "created_at": now, "updated_at": now, "created_by": user["id"]}
        conn.execute(schema.parts.insert().values(**row))
        return {"id": part_id, "code": code, "name": name, "unit": unit, "message": "part created"}

    resp, created = db.idempotent_tx(tenant, "POST /parts", key, fn)
    if created:
        log_event(tenant, user["id"], "part.create", "part", resp["id"], after=resp, category="create")
    return resp


def list_parts(conn, tenant_id: str) -> list[dict[str, Any]]:
    return db.rows(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant_id, schema.parts.c.active.is_(True)).order_by(schema.parts.c.code)))


def update_part(conn, user: dict[str, Any], part_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    part = _part(conn, tenant, part_id)
    code = text_value(data, "code")
    name = text_value(data, "name")
    unit = text_value(data, "unit")
    if not code:
        raise ApiError(422, "code is required", field="code")
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not unit:
        raise ApiError(422, "unit is required", field="unit")
    other = db.first(conn.execute(schema.parts.select().where(schema.parts.c.tenant_id == tenant, schema.parts.c.code == code, schema.parts.c.id != part_id)))
    if other:
        raise ApiError(422, "another part of this customer already has this code", field="code")
    now = db.now_iso()
    conn.execute(schema.parts.update().where(schema.parts.c.id == part_id).values(code=code, name=name, unit=unit, updated_at=now))
    return {"id": part_id, "code": code, "name": name, "unit": unit, "message": "part updated", "_before": part}


def create_store(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    name = (text_value(data, "name") or "").strip()
    code = (text_value(data, "code") or "").strip()
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not code:
        raise ApiError(422, "code is required", field="code")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        existing = db.first(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant, schema.stores.c.code == code)))
        if existing:
            raise ApiError(422, "another store of this customer already has this code", field="code")
        store_id = db.new_id("store")
        now = db.now_iso()
        conn.execute(schema.stores.insert().values(id=store_id, tenant_id=tenant, name=name, code=code, active=True, created_at=now, updated_at=now, created_by=user["id"]))
        return {"id": store_id, "name": name, "code": code, "message": "store created"}

    resp, created = db.idempotent_tx(tenant, "POST /stores", key, fn)
    if created:
        log_event(tenant, user["id"], "store.create", "store", resp["id"], after=resp, category="create")
    return resp


def list_stores(conn, tenant_id: str) -> list[dict[str, Any]]:
    return db.rows(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant_id, schema.stores.c.active.is_(True)).order_by(schema.stores.c.code)))


def update_store(conn, user: dict[str, Any], store_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    store = _store(conn, tenant, store_id)
    name = text_value(data, "name")
    code = text_value(data, "code")
    if not name:
        raise ApiError(422, "name is required", field="name")
    if not code:
        raise ApiError(422, "code is required", field="code")
    other = db.first(conn.execute(schema.stores.select().where(schema.stores.c.tenant_id == tenant, schema.stores.c.code == code, schema.stores.c.id != store_id)))
    if other:
        raise ApiError(422, "another store of this customer already has this code", field="code")
    now = db.now_iso()
    conn.execute(schema.stores.update().where(schema.stores.c.id == store_id).values(name=name, code=code, updated_at=now))
    return {"id": store_id, "name": name, "code": code, "message": "store updated", "_before": store}


def set_level(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    part_id = (text_value(data, "part_id") or "").strip()
    store_id = (text_value(data, "store_id") or "").strip()
    if not part_id:
        raise ApiError(422, "part_id is required", field="part_id")
    if not store_id:
        raise ApiError(422, "store_id is required", field="store_id")
    on_hand = as_whole(data.get("on_hand"), "on_hand")
    reorder = as_whole(data.get("reorder_point"), "reorder_point")
    safety = as_whole(data.get("safety_stock"), "safety_stock")
    if on_hand < 0:
        raise ApiError(422, "on_hand must be 0 or more", field="on_hand")
    if reorder < 0:
        raise ApiError(422, "reorder_point must be 0 or more", field="reorder_point")
    if safety < 0:
        raise ApiError(422, "safety_stock must be 0 or more", field="safety_stock")
    last_count = data.get("last_count")
    current_count = data.get("current_count")
    last_count = None if last_count in (None, "") else as_whole(last_count, "last_count")
    current_count = None if current_count in (None, "") else as_whole(current_count, "current_count")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        _part(conn, tenant, part_id)
        _store(conn, tenant, store_id)
        existing = _level(conn, tenant, part_id, store_id)
        now = db.now_iso()
        if existing:
            level_id = existing["id"]
            conn.execute(
                schema.stock_levels.update().where(schema.stock_levels.c.id == level_id).values(
                    on_hand=on_hand, reorder_point=reorder, safety_stock=safety,
                    last_count=last_count, current_count=current_count,
                    low_notified=False, updated_at=now,
                )
            )
        else:
            level_id = db.new_id("slevel")
            conn.execute(schema.stock_levels.insert().values(
                id=level_id, tenant_id=tenant, part_id=part_id, store_id=store_id,
                on_hand=on_hand, reorder_point=reorder, safety_stock=safety,
                last_count=last_count, current_count=current_count,
                last_movement_at=None, low_notified=False, created_at=now, updated_at=now,
            ))
        return {
            "id": level_id, "part_id": part_id, "store_id": store_id,
            "on_hand": on_hand, "reorder_point": reorder, "safety_stock": safety,
            "message": "stock level set",
        }

    resp, created = db.idempotent_tx(tenant, "POST /stock/levels", key, fn)
    if created:
        log_event(tenant, user["id"], "stock.level.set", "stock", resp["id"], after=resp, category="change")
    return resp


def issue(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    part_id = (text_value(data, "part_id") or "").strip()
    store_id = (text_value(data, "store_id") or "").strip()
    wo_id = (text_value(data, "work_order_id") or "").strip()
    if not part_id:
        raise ApiError(422, "part_id is required", field="part_id")
    if not store_id:
        raise ApiError(422, "store_id is required", field="store_id")
    if not wo_id:
        raise ApiError(422, "work_order_id is required", field="work_order_id")
    quantity = as_whole(data.get("quantity"), "quantity", minimum=1)
    key = text_value(data, "idempotency_key")
    reason = text_value(data, "reason")

    def fn(conn):
        _part(conn, tenant, part_id)
        _store(conn, tenant, store_id)
        level = _ensure_level(conn, tenant, part_id, store_id)
        wo = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.id == wo_id)))
        if wo is None:
            raise ApiError(404, "work order not found")
        if wo["status"] in ("closed", "cancelled"):
            raise ApiError(409, f"work order is {wo['status']} and takes no new stock")
        now = db.now_iso()
        new_on_hand = int(level["on_hand"]) - quantity
        conn.execute(
            schema.stock_levels.update().where(schema.stock_levels.c.id == level["id"]).values(
                on_hand=new_on_hand, last_movement_at=now, updated_at=now,
            )
        )
        mov = _movement(conn, tenant, part_id=part_id, store_id=store_id, work_order_id=wo_id, kind="issue", quantity=-quantity, reason=reason, actor_id=user["id"])
        fresh = _level(conn, tenant, part_id, store_id)
        part = _part(conn, tenant, part_id)
        store = _store(conn, tenant, store_id)
        notification = _raise_low_stock_if_needed(conn, tenant, part, store, fresh)
        return {
            "movement_id": mov["id"], "part_id": part_id, "store_id": store_id,
            "work_order_id": wo_id, "quantity": quantity, "on_hand": new_on_hand,
            "message": "stock issued" + ("; low-stock notice raised" if notification else ""),
        }

    resp, created = db.idempotent_tx(tenant, "POST /stock/issues", key, fn)
    if created:
        log_event(tenant, user["id"], "stock.issue", "stock", resp["movement_id"], after=resp, reason=reason, category="change")
    return resp


def _issued_and_returned(conn, tenant: str, part_id: str, store_id: str, wo_id: str) -> tuple[int, int]:
    moves = db.rows(
        conn.execute(
            schema.stock_movements.select().where(
                schema.stock_movements.c.tenant_id == tenant,
                schema.stock_movements.c.part_id == part_id,
                schema.stock_movements.c.store_id == store_id,
                schema.stock_movements.c.work_order_id == wo_id,
            )
        )
    )
    issued = sum(-int(m["quantity"]) for m in moves if m["kind"] == "issue")
    returned = sum(int(m["quantity"]) for m in moves if m["kind"] in ("return", "cancel_return"))
    return issued, returned


def give_back(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    part_id = (text_value(data, "part_id") or "").strip()
    store_id = (text_value(data, "store_id") or "").strip()
    wo_id = (text_value(data, "work_order_id") or "").strip()
    if not part_id:
        raise ApiError(422, "part_id is required", field="part_id")
    if not store_id:
        raise ApiError(422, "store_id is required", field="store_id")
    if not wo_id:
        raise ApiError(422, "work_order_id is required", field="work_order_id")
    quantity = as_whole(data.get("quantity"), "quantity", minimum=1)
    key = text_value(data, "idempotency_key")
    reason = text_value(data, "reason")

    def fn(conn):
        _part(conn, tenant, part_id)
        _store(conn, tenant, store_id)
        wo = db.first(conn.execute(schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant, schema.work_orders.c.id == wo_id)))
        if wo is None:
            raise ApiError(404, "work order not found")
        level = _ensure_level(conn, tenant, part_id, store_id)
        issued, returned = _issued_and_returned(conn, tenant, part_id, store_id, wo_id)
        available = issued - returned
        if quantity > available:
            raise ApiError(422, f"return exceeds what is still issued to this work order ({available})", field="quantity")
        now = db.now_iso()
        new_on_hand = int(level["on_hand"]) + quantity
        values = {"on_hand": new_on_hand, "last_movement_at": now, "updated_at": now}
        if new_on_hand > int(level["reorder_point"]):
            values["low_notified"] = False
        conn.execute(schema.stock_levels.update().where(schema.stock_levels.c.id == level["id"]).values(**values))
        mov = _movement(conn, tenant, part_id=part_id, store_id=store_id, work_order_id=wo_id, kind="return", quantity=quantity, reason=reason, actor_id=user["id"])
        return {
            "movement_id": mov["id"], "part_id": part_id, "store_id": store_id,
            "work_order_id": wo_id, "quantity": quantity, "on_hand": new_on_hand,
            "message": "stock returned",
        }

    resp, created = db.idempotent_tx(tenant, "POST /stock/returns", key, fn)
    if created:
        log_event(tenant, user["id"], "stock.return", "stock", resp["movement_id"], after=resp, reason=reason, category="change")
    return resp


def adjust(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    part_id = (text_value(data, "part_id") or "").strip()
    store_id = (text_value(data, "store_id") or "").strip()
    if not part_id:
        raise ApiError(422, "part_id is required", field="part_id")
    if not store_id:
        raise ApiError(422, "store_id is required", field="store_id")
    adjustment = as_whole(data.get("adjustment"), "adjustment")
    if adjustment == 0:
        raise ApiError(422, "adjustment must not be zero", field="adjustment")
    reason = text_value(data, "reason")
    if not reason:
        raise ApiError(422, "reason is required", field="reason")
    key = text_value(data, "idempotency_key")

    def fn(conn):
        _part(conn, tenant, part_id)
        _store(conn, tenant, store_id)
        level = _ensure_level(conn, tenant, part_id, store_id)
        now = db.now_iso()
        new_on_hand = int(level["on_hand"]) + adjustment
        values = {"on_hand": new_on_hand, "last_movement_at": now, "updated_at": now}
        if new_on_hand > int(level["reorder_point"]):
            values["low_notified"] = False
        conn.execute(schema.stock_levels.update().where(schema.stock_levels.c.id == level["id"]).values(**values))
        mov = _movement(conn, tenant, part_id=part_id, store_id=store_id, work_order_id=None, kind="adjustment", quantity=adjustment, reason=reason, actor_id=user["id"])
        fresh = _level(conn, tenant, part_id, store_id)
        notification = _raise_low_stock_if_needed(conn, tenant, _part(conn, tenant, part_id), _store(conn, tenant, store_id), fresh) if adjustment < 0 else None
        return {
            "movement_id": mov["id"], "part_id": part_id, "store_id": store_id,
            "adjustment": adjustment, "on_hand": new_on_hand,
            "message": "stock adjusted" + ("; low-stock notice raised" if notification else ""),
        }

    resp, created = db.idempotent_tx(tenant, "POST /stock/adjustments", key, fn)
    if created:
        log_event(tenant, user["id"], "stock.adjust", "stock", resp["movement_id"], after=resp, reason=reason, category="change")
    return resp


def unwind_work_order_issues(conn, tenant_id: str, work_order_id: str, actor_id: str) -> list[dict[str, Any]]:
    moves = db.rows(
        conn.execute(
            schema.stock_movements.select().where(
                schema.stock_movements.c.tenant_id == tenant_id,
                schema.stock_movements.c.work_order_id == work_order_id,
            )
        )
    )
    totals: dict[tuple[str, str], int] = {}
    for m in moves:
        key = (m["part_id"], m["store_id"])
        if m["kind"] == "issue":
            totals[key] = totals.get(key, 0) - int(m["quantity"])
        elif m["kind"] in ("return", "cancel_return"):
            totals[key] = totals.get(key, 0) - int(m["quantity"])
    undone: list[dict[str, Any]] = []
    for (part_id, store_id), outstanding in totals.items():
        if outstanding <= 0:
            continue
        level = _level(conn, tenant_id, part_id, store_id)
        if level is None:
            continue
        now = db.now_iso()
        new_on_hand = int(level["on_hand"]) + outstanding
        values = {"on_hand": new_on_hand, "last_movement_at": now, "updated_at": now}
        if new_on_hand > int(level["reorder_point"]):
            values["low_notified"] = False
        conn.execute(schema.stock_levels.update().where(schema.stock_levels.c.id == level["id"]).values(**values))
        mov = _movement(
            conn, tenant_id, part_id=part_id, store_id=store_id, work_order_id=work_order_id,
            kind="cancel_return", quantity=outstanding, reason="work order cancellation unwind", actor_id=actor_id,
        )
        undone.append({"movement_id": mov["id"], "part_id": part_id, "store_id": store_id, "quantity": outstanding, "on_hand": new_on_hand})
    return undone


def check_low_stock(tenant_id: str) -> list[dict[str, Any]]:
    raised: list[dict[str, Any]] = []
    with db.transaction() as conn:
        levels = db.rows(
            conn.execute(
                schema.stock_levels.select().where(
                    schema.stock_levels.c.tenant_id == tenant_id,
                    schema.stock_levels.c.low_notified.is_(False),
                )
            )
        )
        for level in levels:
            if not _low(level):
                continue
            part = _part(conn, tenant_id, level["part_id"])
            store = _store(conn, tenant_id, level["store_id"])
            notice = _raise_low_stock_if_needed(conn, tenant_id, part, store, level)
            if notice and notice.get("id"):
                raised.append(notice)
    return raised


def position(conn, tenant_id: str, user: dict[str, Any] | None = None) -> dict[str, Any]:
    allowed_pairs: set[tuple[str, str]] | None = None
    if user is not None and user.get("role") not in ("office_manager", "reporting_manager"):
        from app.services import owner_scope
        wos = owner_scope.visible_work_orders(conn, tenant_id, user)
        wo_ids = {w["id"] for w in wos}
        allowed_pairs = set()
        if wo_ids:
            moves = db.rows(conn.execute(schema.stock_movements.select().where(schema.stock_movements.c.tenant_id == tenant_id, schema.stock_movements.c.work_order_id.in_(wo_ids))))
            allowed_pairs = {(m["part_id"], m["store_id"]) for m in moves}
    return stock_adapter.position(conn, tenant_id, allowed_pairs=allowed_pairs)
