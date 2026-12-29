"""Originals stored per team, sniffed from bytes, with sha256 and owning record details."""

from __future__ import annotations

import base64
import os
from typing import Any

from .. import clock
from .. import db as dbmod
from ..adapters import file_hasher, storage
from ..errors import bad_value, conflict, not_found
from ..security import Context
from . import audit_service, file_sniff

RECORD_TYPES = ("pour", "inspection_request", "cylinder_test", "non_conformance")


def _find_record(db: Any, ctx: Context, record_type: str, record_id: Any) -> dict[str, Any]:
    sc = dbmod.scoped(db, ctx.site_team_id)
    table = {
        "pour": "pours",
        "inspection_request": "inspection_requests",
        "cylinder_test": "cylinder_tests",
        "non_conformance": "non_conformances",
    }[record_type]
    rows = sc.read(table, {"id": record_id}, limit=1)
    if not rows:
        raise not_found(record_type.replace("_", " "))
    return rows[0]


def _pour_for(db: Any, ctx: Context, pour_id: Any) -> dict[str, Any] | None:
    rows = dbmod.scoped(db, ctx.site_team_id).read("pours", {"id": pour_id}, limit=1)
    return rows[0] if rows else None


def record_reference(db: Any, ctx: Context, record_type: str, record: dict[str, Any]) -> tuple[str, str]:
    """(reference shown with the file, owning record type)"""
    if record_type == "pour":
        return record.get("reference") or "", "pour"
    if record_type == "inspection_request":
        pour = _pour_for(db, ctx, record.get("pour_id")) or {}
        return pour.get("reference") or "", "inspection_request"
    if record_type == "cylinder_test":
        pour = _pour_for(db, ctx, record.get("pour_id")) or {}
        return pour.get("reference") or "", "cylinder_test"
    if record_type == "non_conformance":
        return record.get("reference") or "", "non_conformance"
    return "", record_type


def _event_time(db: Any, ctx: Context, row: dict[str, Any]) -> Any:
    record_type = row.get("record_type")
    sc = dbmod.scoped(db, ctx.site_team_id)
    if record_type == "pour":
        rows = sc.read("pours", {"id": row.get("record_id")}, limit=1)
        if rows:
            p = rows[0]
            return p.get("placement_started_at") or clock.day_end_site(p["planned_date"]) if p.get("planned_date") else p.get("placement_started_at")
    elif record_type == "inspection_request":
        rows = sc.read("inspection_requests", {"id": row.get("record_id")}, limit=1)
        if rows:
            return rows[0].get("needed_at")
    elif record_type == "cylinder_test":
        rows = sc.read("cylinder_tests", {"id": row.get("record_id")}, limit=1)
        if rows:
            t = rows[0]
            if t.get("result_id"):
                res = sc.read("cylinder_results", {"id": t["result_id"]}, limit=1)
                if res and res[0].get("broken_on"):
                    return clock.day_end_site(res[0]["broken_on"])
            due = clock.add_days(t["cast_date"], int(t.get("break_age_days") or 0))
            return clock.day_end_site(due)
    elif record_type == "non_conformance":
        rows = sc.read("non_conformances", {"id": row.get("record_id")}, limit=1)
        if rows:
            return rows[0].get("found_at")
    return None


def odd_flags(db: Any, ctx: Context, row: dict[str, Any]) -> dict[str, Any]:
    sc = dbmod.scoped(db, ctx.site_team_id)
    same = sc.read("evidence_files", {"sha256": row.get("sha256"), "id": {"!=": row.get("id")}})
    used_before = any(
        (o.get("record_type"), o.get("record_id")) != (row.get("record_type"), row.get("record_id"))
        for o in same
    )
    event_time = _event_time(db, ctx, row)
    uploaded = row.get("uploaded_at")
    out_of_date = bool(event_time is not None and uploaded is not None and clock.to_site(uploaded) > clock.to_site(event_time))
    odd = []
    if used_before:
        odd.append("used before")
    if out_of_date:
        odd.append("out of date")
    return {"used_before": used_before, "out_of_date": out_of_date, "odd": odd}


def evidence_summary(db: Any, ctx: Context, row: dict[str, Any]) -> dict[str, Any]:
    flags = odd_flags(db, ctx, row)
    return {
        "file_id": row["id"],
        "filename": row.get("filename"),
        "content_type": row.get("content_type"),
        "kind": row.get("kind"),
        "inline": bool(row.get("inline")),
        "sha256": row.get("sha256"),
        "size": row.get("size"),
        "caption": row.get("caption"),
        "uploaded_by": row.get("uploaded_by_name") or row.get("uploaded_by"),
        "uploaded_by_id": row.get("uploaded_by"),
        "uploaded_at": clock.iso_site(row.get("uploaded_at")),
        "record_type": row.get("record_type"),
        "record_reference": row.get("record_reference"),
        "record_id": row.get("record_id"),
        "state": row.get("state"),
        "withdrawn_by": row.get("withdrawn_by"),
        "withdrawn_at": clock.iso_site(row.get("withdrawn_at")),
        "withdraw_reason": row.get("withdraw_reason"),
        **flags,
    }


def upload(db: Any, ctx: Context, record_type: str, record_id: Any, raw: bytes,
           filename: str | None, caption: str | None = None) -> dict[str, Any]:
    record = _find_record(db, ctx, record_type, record_id)
    if not raw:
        raise bad_value("file", "the file is empty")
    clean_name = os.path.basename((filename or "file").replace("\\", "/"))[:255] or "file"
    sniffed = file_sniff.sniff(raw)
    stored = storage.store_bytes(ctx.site_team_id, clean_name, raw)
    if not stored.get("stored"):
        raise conflict("the file could not be stored: " + str(stored.get("error") or "storage error"))
    storage_file_id = stored["file_id"]
    hashed = file_hasher.sha256_of_stored(ctx.site_team_id, storage_file_id)
    if not hashed.get("ok"):
        raise conflict("the file could not be hashed: " + str(hashed.get("error") or "hash error"))
    reference, _ = record_reference(db, ctx, record_type, record)
    sc = dbmod.scoped(db, ctx.site_team_id)
    file_id = sc.insert("evidence_files", {
        "record_type": record_type,
        "record_id": int(record_id),
        "record_reference": reference,
        "storage_file_id": storage_file_id,
        "filename": clean_name,
        "content_type": sniffed["content_type"],
        "kind": sniffed["kind"],
        "inline": sniffed["inline"],
        "sha256": hashed["sha256"],
        "size": len(raw),
        "caption": caption,
        "uploaded_by": ctx.user_id,
        "uploaded_by_name": ctx.name,
        "uploaded_at": clock.now_utc(),
        "state": "active",
    })
    audit_service.log_event(ctx.site_team_id, ctx.user_id, "evidence.upload",
                            resource_type=record_type, resource_id=record_id,
                            details={"file_id": file_id, "filename": clean_name, "sha256": hashed["sha256"],
                                     "content_type": sniffed["content_type"]})
    row = sc.read("evidence_files", {"id": file_id}, limit=1)[0]
    summary = evidence_summary(db, ctx, row)
    return {
        "file_id": file_id,
        "filename": clean_name,
        "content_type": sniffed["content_type"],
        "kind": sniffed["kind"],
        "inline": sniffed["inline"],
        "sha256": hashed["sha256"],
        "caption": caption,
        "record_type": record_type,
        "record_reference": reference,
        "uploaded_by": ctx.name,
        "uploaded_at": summary["uploaded_at"],
        **{k: summary[k] for k in ("used_before", "out_of_date", "odd")},
    }


def list_files(db: Any, ctx: Context, record_type: str, record_reference: str) -> list[dict[str, Any]]:
    sc = dbmod.scoped(db, ctx.site_team_id)
    rows = sc.read("evidence_files", {"record_type": record_type, "record_reference": record_reference}, order="-id")
    return [evidence_summary(db, ctx, r) for r in rows]


def file_row(db: Any, ctx: Context, file_id: Any) -> dict[str, Any]:
    rows = dbmod.scoped(db, ctx.site_team_id).read("evidence_files", {"id": file_id}, limit=1)
    if not rows:
        raise not_found("evidence file")
    return rows[0]


def content(db: Any, ctx: Context, file_id: Any) -> dict[str, Any]:
    row = file_row(db, ctx, file_id)
    fetched = storage.retrieve_bytes(ctx.site_team_id, row["storage_file_id"])
    if not fetched.get("found"):
        raise not_found("the original file")
    raw = fetched["raw"]
    summary = evidence_summary(db, ctx, row)
    disposition = "inline" if row.get("inline") else "attachment"
    return {
        "content_base64": base64.b64encode(raw).decode("ascii"),
        "content_type": row.get("content_type"),
        "filename": row.get("filename"),
        "disposition": disposition,
        "sha256": row.get("sha256"),
        "uploaded_by": summary["uploaded_by"],
        "uploaded_at": summary["uploaded_at"],
        "record_type": row.get("record_type"),
        "record_reference": row.get("record_reference"),
        "file_id": row["id"],
        "caption": row.get("caption"),
        "state": row.get("state"),
        "size": len(raw),
        **{k: summary[k] for k in ("used_before", "out_of_date", "odd")},
    }


def is_active_image(db: Any, ctx: Context, file_id: Any, *, record_type: str | None = None,
                    record_id: Any = None) -> dict[str, Any] | None:
    try:
        row = file_row(db, ctx, file_id)
    except Exception:
        return None
    if row.get("state") != "active":
        return None
    mime = (row.get("content_type") or "").lower()
    if not mime.startswith("image/"):
        return None
    if record_type is not None and row.get("record_type") != record_type:
        return None
    if record_id is not None and row.get("record_id") != int(record_id):
        return None
    return row
