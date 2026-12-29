"""Builds formula-safe CSV and PDF/Excel reports from the signed-in site team's records only."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
from datetime import date
from typing import Any

from fastapi import HTTPException

from .. import clock
from .. import db as dbmod
from ..adapters import document_writer, file_hasher, storage
from ..security import Context
from . import audit_service, records

DATASETS = ("pours", "inspection_requests", "cylinder_tests", "non_conformances")
FORMATS = ("csv", "pdf", "xlsx")
ALL_STATES = (
    "planned", "inspection_requested", "inspected", "placed", "signed_off", "called_off",
    "requested", "approved", "refused", "withdrawn",
    "cast", "awaited", "broken", "written_off",
    "raised", "action_agreed", "closed", "accepted",
)

CONTENT_TYPES = {
    "csv": "text/csv",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _in_range(day: date | None, from_date: date, to_date: date) -> bool:
    if day is None:
        return False
    return from_date <= day <= to_date


def _match_area(pour: dict[str, Any] | None, area: str | None) -> bool:
    if not area:
        return True
    if not pour:
        return False
    return area.lower() in (pour.get("area_element") or "").lower()


def _match_ref(pour: dict[str, Any] | None, reference: str | None, extra: str | None = None) -> bool:
    if not reference:
        return True
    needle = reference.lower()
    if pour and needle in (pour.get("reference") or "").lower():
        return True
    if extra and needle in extra.lower():
        return True
    return False


def gather(db: Any, team_id: Any, dataset: str, filters: dict[str, Any]) -> dict[str, Any]:
    sc = dbmod.scoped(db, team_id)
    from_date: date = filters["from_date"]
    to_date: date = filters["to_date"]
    area = filters.get("area")
    state_filter = filters.get("state")
    reference = filters.get("reference")
    today = clock.today_site()
    pours = sc.read("pours", order="id")
    pour_by_id = {p["id"]: p for p in pours}

    if dataset == "pours":
        headers = [
            "Reference", "Area / Element", "Planned date", "Mix grade", "Expected volume (m3)",
            "Placed volume (m3)", "State", "Closed", "Placement started", "Placement ended",
            "Placement method", "Docket numbers", "Open non-conformances", "Awaited tests",
        ]
        rows: list[list[Any]] = []
        for p in pours:
            if not _in_range(p.get("planned_date"), from_date, to_date):
                continue
            if not _match_area(p, area) or not _match_ref(p, reference):
                continue
            if state_filter and p.get("state") != state_filter:
                continue
            summary = records.pour_summary(db, team_id, p, today)
            closed = records.pour_is_closed(p)
            rows.append([
                p.get("reference"), p.get("area_element"),
                p.get("planned_date").isoformat() if p.get("planned_date") else None, p.get("mix_grade"),
                records.num(p.get("expected_volume_m3")), records.num(p.get("volume_placed_m3")),
                p.get("state"), "closed" if closed else "open",
                clock.iso_site(p.get("placement_started_at")), clock.iso_site(p.get("placement_ended_at")),
                p.get("placement_method"), p.get("docket_numbers"),
                "; ".join(summary["open_non_conformances"]) or "", summary["awaited_test_count"],
            ])
        title = "Pour register"
        return {"headers": headers, "rows": rows, "title": title}

    if dataset == "inspection_requests":
        headers = [
            "Request ID", "Pour reference", "Area / Element", "Needed at", "Checks", "State", "Closed",
            "Overdue", "Requested at", "Answered at", "Answered by", "Refusal reason",
            "Withdrawn at", "Withdrawn by", "Withdrawal reason",
        ]
        rows = []
        for r in sc.read("inspection_requests", order="id"):
            pour = pour_by_id.get(r.get("pour_id"))
            needed_day = clock.date_site(r.get("needed_at"))
            if not _in_range(needed_day, from_date, to_date):
                continue
            if not _match_area(pour, area) or not _match_ref(pour, reference):
                continue
            if state_filter and r.get("state") != state_filter:
                continue
            closed = r.get("state") in ("approved", "refused", "withdrawn")
            rows.append([
                r["id"], (pour or {}).get("reference"), r.get("area_element"),
                clock.iso_site(r.get("needed_at")), r.get("checks_description"), r.get("state"),
                "closed" if closed else "open", "yes" if records.request_overdue(r, pour or {}, today) else "no",
                clock.iso_site(r.get("requested_at")), clock.iso_site(r.get("answered_at")), r.get("answered_by"),
                r.get("refusal_reason"), clock.iso_site(r.get("withdrawn_at")), r.get("withdrawn_by"), r.get("withdraw_reason"),
            ])
        title = "Inspection requests"
        return {"headers": headers, "rows": rows, "title": title}

    if dataset == "cylinder_tests":
        headers = [
            "Test ID", "Pour reference", "Area / Element", "Specimen ID", "Break age (days)", "Cast date",
            "Due date", "Specified strength (MPa)", "Diameter (mm)", "State", "Closed", "Broken on",
            "Load (kN)", "Strength (MPa)", "Passed", "Crushed by", "Overdue",
        ]
        rows = []
        for t in sc.read("cylinder_tests", order="id"):
            pour = pour_by_id.get(t.get("pour_id"))
            if not _in_range(t.get("cast_date"), from_date, to_date):
                continue
            if not _match_area(pour, area) or not _match_ref(pour, reference):
                continue
            summary = records.test_summary(db, team_id, t, today, pour)
            if state_filter and summary["state"] != state_filter:
                continue
            rows.append([
                t["id"], (pour or {}).get("reference"), (pour or {}).get("area_element"), t.get("specimen_id"),
                t.get("break_age_days"),
                t.get("cast_date").isoformat() if t.get("cast_date") else None,
                summary["due_date"].isoformat() if isinstance(summary["due_date"], date) else summary["due_date"],
                records.num(t.get("specified_strength_mpa")), records.num(t.get("diameter_mm")),
                summary["state"], "closed" if summary["closed"] else "open",
                summary["broken_on"].isoformat() if isinstance(summary["broken_on"], date) else summary["broken_on"],
                summary["load_kn"], summary["strength_mpa"],
                ("yes" if summary["passed"] else "no") if summary["passed"] is not None else "",
                summary["crushed_by"], "yes" if summary["overdue"] else "no",
            ])
        title = "Cylinder tests"
        return {"headers": headers, "rows": rows, "title": title}

    if dataset == "non_conformances":
        headers = [
            "NCR reference", "Pour reference", "Area / Element", "Description", "Location", "Found at",
            "Found by", "State", "Closed", "Prior NCR", "Corrective action", "Assigned to",
            "Action taken", "Closed by", "Closed at", "Acceptance reason", "Accepted by", "Accepted at",
        ]
        rows = []
        for n in sc.read("non_conformances", order="id"):
            pour = pour_by_id.get(n.get("pour_id"))
            found_day = clock.date_site(n.get("found_at"))
            if not _in_range(found_day, from_date, to_date):
                continue
            if not _match_area(pour, area) or not _match_ref(pour, reference, n.get("reference")):
                continue
            if state_filter and n.get("state") != state_filter:
                continue
            closed = n.get("state") in ("closed", "accepted")
            rows.append([
                n.get("reference"), (pour or {}).get("reference"), (pour or {}).get("area_element"),
                n.get("description"), n.get("location"), clock.iso_site(n.get("found_at")), n.get("found_by"),
                n.get("state"), "closed" if closed else "open", n.get("prior_ncr_reference"),
                n.get("corrective_action"), n.get("assigned_to_id"), n.get("action_taken"), n.get("closed_by"),
                clock.iso_site(n.get("closed_at")), n.get("acceptance_reason"),
                n.get("accepted_by"), clock.iso_site(n.get("accepted_at")),
            ])
        title = "Non-conformances"
        return {"headers": headers, "rows": rows, "title": title}

    raise HTTPException(status_code=422, detail=f"dataset: must be one of {', '.join(DATASETS)}")


def safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(FORMULA_TRIGGERS):
        return "'" + value
    return value


def to_csv(headers: list[str], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([str(h) for h in headers])
    for row in rows:
        out = []
        for cell in row:
            if cell is None:
                out.append("")
            elif isinstance(cell, str):
                out.append(safe_cell(cell))
            else:
                out.append(cell)
        writer.writerow(out)
    return buffer.getvalue().encode("utf-8")


def _document_content(title: str, headers: list[str], rows: list[list[Any]], from_date: date, to_date: date) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = [
        {"type": "paragraph", "text": f"Period: {from_date.isoformat()} to {to_date.isoformat()} (site time zone). Closed records are shown as closed."},
    ]
    if not rows:
        parts.append({"type": "paragraph", "text": "No records match the chosen period and filters."})
        return parts
    table_rows = []
    for row in rows:
        clean_row = []
        for cell in row:
            if cell is None:
                clean_row.append("")
            elif isinstance(cell, bool):
                clean_row.append("yes" if cell else "no")
            elif isinstance(cell, date):
                clean_row.append(cell.isoformat())
            elif isinstance(cell, str):
                clean_row.append(cell)
            else:
                clean_row.append(cell)
        table_rows.append(clean_row)
    parts.append({
        "type": "table",
        "title": title,
        "headers": list(headers),
        "rows": table_rows,
        "source": "CON101 site team records",
    })
    return parts


def make_export(db: Any, ctx: Context, dataset: str, fmt: str, filters: dict[str, Any]) -> dict[str, Any]:
    gathered = gather(db, ctx.site_team_id, dataset, filters)
    headers = gathered["headers"]
    rows = gathered["rows"]
    title = gathered["title"]
    from_date, to_date = filters["from_date"], filters["to_date"]
    base_name = f"{dataset}_{from_date.isoformat()}_{to_date.isoformat()}"
    if fmt == "csv":
        raw = to_csv(headers, rows)
        filename = base_name + ".csv"
        content_type = CONTENT_TYPES["csv"]
    else:
        content = _document_content(f"{title} {from_date.isoformat()} to {to_date.isoformat()}", headers, rows, from_date, to_date)
        doc = document_writer.write(f"{title} {from_date.isoformat()} to {to_date.isoformat()}", content, fmt, base_name)
        if not doc.get("ok"):
            raise HTTPException(status_code=422, detail=f"export could not be written: {doc.get('error')}")
        file_info = doc["file"]
        raw = base64.b64decode(file_info["content_base64"])
        filename = file_info.get("file_name") or f"{base_name}.{fmt}"
        content_type = file_info.get("mime_type") or CONTENT_TYPES[fmt]
    stored = storage.store_bytes(ctx.site_team_id, filename, raw)
    if not stored.get("stored"):
        raise HTTPException(status_code=409, detail="the export could not be stored")
    hashed = file_hasher.sha256_of_stored(ctx.site_team_id, stored["file_id"])
    sha256 = hashed.get("sha256") if hashed.get("ok") else hashlib.sha256(raw).hexdigest()
    sc = dbmod.scoped(db, ctx.site_team_id)
    export_id = sc.insert("exports", {
        "dataset": dataset,
        "format": fmt,
        "filename": filename,
        "content_type": content_type,
        "storage_file_id": stored["file_id"],
        "sha256": sha256,
        "row_count": len(rows),
        "filters": {
            "from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
            "area": filters.get("area"), "state": filters.get("state"), "reference": filters.get("reference"),
        },
        "created_by": ctx.user_id,
        "created_at": clock.now_utc(),
    })
    audit_service.log_event(ctx.site_team_id, ctx.user_id, f"export.{dataset}",
                            resource_type="export", resource_id=export_id,
                            details={"format": fmt, "row_count": len(rows), "filename": filename})
    return {"export_id": export_id, "filename": filename, "format": fmt,
            "row_count": len(rows), "sha256": sha256}


def get_export(db: Any, ctx: Context, export_id: Any) -> dict[str, Any]:
    rows = dbmod.scoped(db, ctx.site_team_id).read("exports", {"id": export_id}, limit=1)
    if not rows:
        raise HTTPException(status_code=404, detail="export was not found")
    row = rows[0]
    fetched = storage.retrieve_bytes(ctx.site_team_id, row["storage_file_id"])
    if not fetched.get("found"):
        raise HTTPException(status_code=404, detail="the export file was not found")
    raw = fetched["raw"]
    return {
        "filename": row.get("filename"),
        "content_type": row.get("content_type"),
        "sha256": row.get("sha256"),
        "content_base64": base64.b64encode(raw).decode("ascii"),
        "size": len(raw),
        "row_count": row.get("row_count"),
        "format": row.get("format"),
    }
