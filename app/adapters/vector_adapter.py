"""Small register search over the tenant's own structured rows; uploaded workbooks are never indexed."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import or_

from app import schema
from app.adapters import database_adapter as db


def _tokens(query: str) -> list[str]:
    return [t for t in re.findall(r"[A-Za-z0-9\u0600-\u06FF]+", query or "") if len(t) > 1][:12]


def search(conn, tenant_id: str, query: str, owner_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    tokens = _tokens(query)
    found: list[dict[str, Any]] = []
    # Buildings
    stmt = schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id)
    if owner_id:
        stmt = stmt.where(schema.buildings.c.owner_id == owner_id)
    for row in db.rows(conn.execute(stmt.limit(200))):
        hay = f"{row['code']} {row['name']} {row['address']}".casefold()
        score = sum(1 for t in tokens if t.casefold() in hay)
        if score or not tokens:
            found.append({"resource_type": "building", "resource_id": row["id"], "label": f"{row['code']} {row['name']}", "owner_id": row["owner_id"], "score": score})
    # Work orders
    stmt = schema.work_orders.select().where(schema.work_orders.c.tenant_id == tenant_id)
    if owner_id:
        stmt = stmt.where(schema.work_orders.c.owner_id == owner_id)
    for row in db.rows(conn.execute(stmt.limit(500))):
        hay = f"{row['work_order_no']} {row['title']} {row['description']} {row['status']} {row['priority']}".casefold()
        score = sum(1 for t in tokens if t.casefold() in hay)
        if score or not tokens:
            found.append({"resource_type": "work_order", "resource_id": row["id"], "label": f"{row['work_order_no']} {row['title']}", "owner_id": row["owner_id"], "score": score})
    # Contractors
    for row in db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant_id).limit(200))):
        hay = f"{row['name']} {row['trade_licence_no']}".casefold()
        score = sum(1 for t in tokens if t.casefold() in hay)
        if score or not tokens:
            found.append({"resource_type": "contractor", "resource_id": row["id"], "label": row["name"], "score": score})
    # Owners (only office scope)
    if not owner_id:
        for row in db.rows(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant_id).limit(200))):
            hay = f"{row['name']} {row.get('contact_email') or ''}".casefold()
            score = sum(1 for t in tokens if t.casefold() in hay)
            if score or not tokens:
                found.append({"resource_type": "owner", "resource_id": row["id"], "label": row["name"], "score": score})
    found.sort(key=lambda x: (-int(x.get("score") or 0), x["resource_type"], x["label"]))
    return found[:limit]
