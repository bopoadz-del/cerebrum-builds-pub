"""Standalone recurrence risk records: the same defect on the same work type or from the same supplier."""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from .clock import now_utc
from .store import store


def risk_view(row: dict[str, Any]) -> dict[str, Any]:
    try:
        ncr_ids = json.loads(row.get("ncr_ids_json") or "[]")
    except Exception:
        ncr_ids = []
    return {
        "recurrence_risk_id": row["id"], "defect_type": row.get("defect_type"),
        "work_type": row.get("work_type"), "supplier_name": row.get("supplier_name"),
        "occurrence_count": int(row.get("occurrence_count") or 0), "ncr_ids": ncr_ids,
        "risk_level": row.get("risk_level"), "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _matches(one: dict[str, Any], two: dict[str, Any]) -> bool:
    if str(one.get("defect_type") or "").strip().lower() != str(two.get("defect_type") or "").strip().lower():
        return False
    same_work = str(one.get("work_type") or "").strip().lower() == str(two.get("work_type") or "").strip().lower()
    same_supplier = str(one.get("supplier_name") or "").strip().lower() == str(two.get("supplier_name") or "").strip().lower()
    # a blank value is not a match by itself
    if same_work and str(one.get("work_type") or "").strip():
        return True
    if same_supplier and str(one.get("supplier_name") or "").strip():
        return True
    return False


def update_recurrence(t: Any, customer_id: str, ncr: dict[str, Any]) -> Optional[str]:
    """Called in the same transaction as the NCR insert. Returns a recurrence risk id when this is a repeat."""
    now = now_utc().isoformat()
    risks = t.read("recurrence_risks", {"customer_id": customer_id})
    for risk in risks:
        if _matches(risk, ncr):
            try:
                ids = json.loads(risk.get("ncr_ids_json") or "[]")
            except Exception:
                ids = []
            if ncr["id"] not in ids:
                ids.append(ncr["id"])
            count = int(risk.get("occurrence_count") or 0) + (0 if ncr["id"] in ids[:-1] else 1)
            t.update("recurrence_risks", {"occurrence_count": count, "ncr_ids_json": json.dumps(ids),
                                          "updated_at": now, "risk_level": "High" if count >= 3 else "Repeat risk"},
                     {"id": risk["id"]})
            return risk["id"]
    earlier = [r for r in t.read("nonconformances", {"customer_id": customer_id}) if r["id"] != ncr["id"] and _matches(r, ncr)]
    if not earlier:
        return None
    ids = [r["id"] for r in earlier] + [ncr["id"]]
    rid = "risk_" + uuid.uuid4().hex
    t.insert("recurrence_risks", {
        "id": rid, "customer_id": customer_id, "defect_type": ncr.get("defect_type"),
        "work_type": ncr.get("work_type"), "supplier_name": ncr.get("supplier_name"),
        "occurrence_count": len(ids), "ncr_ids_json": json.dumps(ids),
        "risk_level": "High" if len(ids) >= 3 else "Repeat risk", "created_at": now, "updated_at": now,
    })
    for r in earlier:
        t.update("nonconformances", {"recurrence_risk_id": rid}, {"id": r["id"]})
    return rid


def risk_for_ncr(ncr: dict[str, Any]) -> Optional[dict[str, Any]]:
    rid = ncr.get("recurrence_risk_id")
    if rid:
        row = store().get("recurrence_risks", rid)
        if row:
            return risk_view(row)
    for row in store().read("recurrence_risks", {"customer_id": ncr["customer_id"]}):
        try:
            ids = json.loads(row.get("ncr_ids_json") or "[]")
        except Exception:
            ids = []
        if ncr["id"] in ids:
            return risk_view(row)
    return None


def list_risks(customer_id: str) -> list[dict[str, Any]]:
    return [risk_view(r) for r in store().read("recurrence_risks", {"customer_id": customer_id}, order="updated_at")]
