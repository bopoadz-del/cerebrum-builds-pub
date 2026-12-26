"""Record-derived document forms exported through the document_writer block (Word, Excel, PDF).

All times are formatted in the project's zone, tables repeat their headers and numeric cells stay
numeric, and text that begins with a spreadsheet formula character is neutralised before the block sees it.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from factory_stamped.store_blocks import run

from .clock import format_local, now_utc
from .errors import AppError, unprocessable
from .store import store

FORMATS = ("pdf", "docx", "xlsx")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in _FORMULA_START and not _looks_number(value):
        return "'" + value
    return value


def _looks_number(text: str) -> bool:
    try:
        float(text.strip())
        return True
    except Exception:
        return False


def _safe_row(row: Any) -> Any:
    if isinstance(row, (list, tuple)):
        return [_safe_row(v) for v in row]
    return safe_text(row) if isinstance(row, str) else row


def _loads(text: Any, default: Any) -> Any:
    try:
        return json.loads(text) if isinstance(text, str) and text else default
    except Exception:
        return default


def write_document(title: str, content: list[dict[str, Any]], fmt: str, file_stem: str) -> dict[str, Any]:
    if fmt not in FORMATS:
        raise unprocessable("format must be one of: pdf, docx, xlsx", "format")
    try:
        res = run("document_writer", input={"title": title, "content": content, "format": fmt, "file_name": file_stem})
    except Exception as exc:
        raise AppError(503, f"the document could not be written: {exc}") from exc
    files = res.get("files") or []
    if not files:
        raise AppError(503, "the document writer returned no file")
    f = files[0]
    return {
        "file_name": f["file_name"], "format": f["format"], "size_bytes": f["size"],
        "sha256": f["sha256"], "content_base64": f["content_base64"],
    }


def _project_tz(project_id: Optional[str]) -> str:
    if not project_id:
        return ""
    p = store().get("projects", project_id)
    return (p or {}).get("timezone") or ""


def _evidence_bullets(customer_id: str, record_type: str, record_id: str) -> list[str]:
    rows = store().read("evidence_files", {"customer_id": customer_id, "record_type": record_type, "record_id": record_id})
    return [f"{r.get('original_filename')} | sha256 {r.get('sha256')} | {r.get('description')} | uploaded by {r.get('uploaded_by_name')} | expires {r.get('expires_on') or 'none'}"
            for r in rows] or ["No evidence attached"]


def _temperature_hold_rows(customer_id: str, project_id: Optional[str], pour_ids: Optional[list[str]] = None) -> list[list[Any]]:
    rows_out = []
    where: dict[str, Any] = {"customer_id": customer_id}
    if project_id:
        where["project_id"] = project_id
    excs = store().read("temperature_exceedances", where, order="created_at")
    for e in excs:
        if pour_ids is not None and e.get("pour_id") not in pour_ids:
            continue
        decisions = store().read("exceedance_decisions", {"customer_id": customer_id, "exceedance_id": e["id"]}, order="created_at")
        d = decisions[-1] if decisions else {}
        rows_out.append(_safe_row([
            e["id"], e.get("pour_id"), e.get("arrival_temperature_c"), e.get("limit_temperature_c"),
            e.get("limit_source"), e.get("status"), e.get("authorised_role") or "none named",
            d.get("decision") or "awaiting decision", d.get("decider_name") or "", d.get("reason") or "",
            d.get("reference") or "", bool(d.get("same_person")),
        ]))
    return rows_out


def build_pour_document(customer_id: str, pour: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = _project_tz(pour.get("project_id"))
    pid = pour["id"]
    content: list[dict[str, Any]] = []
    sections = ["overview", "reconciliation", "inspection_requests", "nonconformances", "temperature_readings",
                "early_strength", "striking_assessments", "over_temperature_holds", "evidence", "closeout"]
    content.append({"type": "heading", "text": "Pour overview", "level": 1})
    content.append({"type": "table", "headers": ["Field", "Value"], "rows": _safe_row([
        ["Element", pour.get("element_name")], ["Location", pour.get("location")],
        ["Drawing", pour.get("drawing_ref")], ["Specification", pour.get("spec_ref")],
        ["Grade", pour.get("concrete_grade")], ["Mass concrete", bool(pour.get("mass_concrete"))],
        ["Status", pour.get("status")], ["Hold reason", pour.get("hold_reason") or "none"],
        ["Planned net volume (m3)", pour.get("net_planned_volume_m3")],
        ["Order volume (m3)", pour.get("order_volume_m3") or "waste not given"],
        ["Started", format_local(pour.get("started_at"), tz) if pour.get("started_at") else "not started"],
        ["Finished", format_local(pour.get("finished_at"), tz) if pour.get("finished_at") else "not finished"],
    ]), "source": "product records"})
    content.append({"type": "heading", "text": "Volume reconciliation", "level": 2})
    recs = store().read("reconciliations", {"customer_id": customer_id, "pour_id": pid}, order="created_at")
    if recs:
        content.append({"type": "table", "headers": ["Planned m3", "Poured m3", "Difference m3", "Difference %", "Grade", "Reason"],
                        "rows": _safe_row([[r.get("planned_volume_m3"), r.get("volume_poured_m3"), r.get("difference_m3"),
                                            r.get("difference_percent"), r.get("deviation_grade"), r.get("deviation_reason") or "not given"]
                                           for r in recs]), "source": "formula 2"})
    else:
        content.append({"type": "paragraph", "text": "Not reconciled: the pour is not finished."})
    content.append({"type": "heading", "text": "Inspection requests and results", "level": 2})
    irs = store().read("inspection_requests", {"customer_id": customer_id, "pour_id": pid}, order="created_at")
    if irs:
        rows = []
        for ir in irs:
            res = store().get("inspection_results", ir["current_result_id"]) if ir.get("current_result_id") else {}
            rows.append([ir.get("ir_number"), ir.get("activity"), ir.get("status"),
                         (res or {}).get("result") or "no result", ir.get("notice_hours"),
                         ir.get("required_notice_hours"), format_local(ir.get("requested_at"), tz)])
        content.append({"type": "table", "headers": ["IR", "Activity", "Status", "Result", "Notice h", "Required h", "Requested"],
                        "rows": _safe_row(rows), "source": "inspection requests"})
    else:
        content.append({"type": "paragraph", "text": "No inspection request recorded."})
    content.append({"type": "heading", "text": "Non-conformances", "level": 2})
    ncrs = store().read("nonconformances", {"customer_id": customer_id, "pour_id": pid}, order="created_at")
    if ncrs:
        content.append({"type": "table", "headers": ["NCR", "Status", "Severity", "Disposition", "Required action", "Location"],
                        "rows": _safe_row([[n.get("ncr_number"), n.get("status"), n.get("severity"),
                                            n.get("disposition") or "not set", n.get("required_action"), n.get("location")]
                                           for n in ncrs]), "source": "non-conformance records"})
    else:
        content.append({"type": "paragraph", "text": "No non-conformance recorded."})
    content.append({"type": "heading", "text": "Temperature readings", "level": 2})
    temps = [r for r in store().read("temperature_readings", {"customer_id": customer_id, "pour_id": pid}, order="reading_order")
             if not r.get("superseded_by")]
    if temps:
        content.append({"type": "table", "headers": ["#", "Temperature C", "Duration h", "Core C", "Surface C", "Difference C", "Risk"],
                        "rows": _safe_row([[t.get("reading_order"), t.get("temperature_c"), t.get("duration_hours"),
                                            t.get("core_temperature_c") if t.get("core_temperature_c") not in (None, "") else "missing",
                                            t.get("surface_temperature_c") if t.get("surface_temperature_c") not in (None, "") else "missing",
                                            t.get("difference_c") if t.get("difference_c") not in (None, "") else "missing",
                                            "YES" if t.get("risk") else "no"] for t in temps]),
                        "source": "temperature readings"})
    else:
        content.append({"type": "paragraph", "text": "No temperature readings recorded."})
    formula_rows = store().read("formula_results", {"customer_id": customer_id, "record_id": pid}, order="created_at")
    early = [f for f in formula_rows if f.get("formula_key") == "formula_3"]
    content.append({"type": "heading", "text": "Early strength (formwork support only; not an acceptance result)", "level": 2})
    if early:
        latest = early[-1]
        res = _loads(latest.get("result_json"), {})
        content.append({"type": "table", "headers": ["Result", "Value", "Unit", "Label"],
                        "rows": _safe_row([
                            ["Maturity index", res.get("maturity_index"), "degC.h", latest.get("label")],
                            ["Equivalent age", res.get("equivalent_age_days"), "days", latest.get("label")],
                            ["Strength share", res.get("display_strength_share"), "%", latest.get("label")],
                            ["Early strength", res.get("early_strength_nmm2"), "N/mm2", latest.get("label")],
                        ]), "source": "formula 3"})
    else:
        content.append({"type": "paragraph", "text": "No early strength worked out."})
    content.append({"type": "heading", "text": "Formwork striking assessments", "level": 2})
    assessments = store().read("striking_assessments", {"customer_id": customer_id, "pour_id": pid}, order="created_at")
    if assessments:
        content.append({"type": "table", "headers": ["Assessment", "Status", "H hours", "Floor h", "Strength met", "Source", "Answer"],
                        "rows": _safe_row([[a["id"], a.get("status"), a.get("h_hours"), a.get("floor_hours"),
                                            "yes" if a.get("strength_met") else "no", a.get("strength_source"),
                                            a.get("answer")] for a in assessments]), "source": "formula 4"})
    else:
        content.append({"type": "paragraph", "text": "No striking assessment recorded."})
    content.append({"type": "heading", "text": "Over-temperature holds and decisions", "level": 2})
    hold_rows = _temperature_hold_rows(customer_id, pour.get("project_id"), [pid])
    if hold_rows:
        content.append({"type": "table", "headers": ["Exceedance", "Pour", "Arrival C", "Limit C", "Limit source", "Status",
                                                      "Authorised role", "Decision", "Decider", "Reason", "Reference", "Same person"],
                        "rows": hold_rows, "source": "temperature exceedance records"})
    else:
        content.append({"type": "paragraph", "text": "No over-temperature hold recorded for this pour."})
    content.append({"type": "heading", "text": "Evidence", "level": 2})
    content.append({"type": "bullets", "items": _evidence_bullets(customer_id, "pour", pid)})
    content.append({"type": "heading", "text": "Closeout", "level": 2})
    cond = _closing_conditions(customer_id, pour)
    content.append({"type": "table", "headers": ["Condition", "Met"],
                    "rows": _safe_row([[k, "yes" if v else "no"] for k, v in cond.items()]), "source": "closeout readiness"})
    return f"Pour {pour.get('element_name')} closeout summary", content, sections


def _closing_conditions(customer_id: str, pour: dict[str, Any]) -> dict[str, bool]:
    pid = pour["id"]
    irs = store().read("inspection_requests", {"customer_id": customer_id, "pour_id": pid})
    inspection_accepted = False
    for ir in irs:
        if ir.get("current_result_id"):
            res = store().get("inspection_results", ir["current_result_id"])
            if res and res.get("result") == "ACCEPTED":
                inspection_accepted = True
    accs = store().read("strength_acceptances", {"customer_id": customer_id, "pour_id": pid}, order="created_at")
    strength_accepted = bool(accs and accs[-1].get("status") == "accepted")
    ncrs = store().read("nonconformances", {"customer_id": customer_id, "pour_id": pid})
    all_ncrs_closed = all(n.get("status") == "CLOSED" for n in ncrs)
    return {"inspection_accepted": inspection_accepted, "strength_accepted": strength_accepted,
            "all_ncrs_closed": all_ncrs_closed}


def build_striking_document(customer_id: str, pour: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = _project_tz(pour.get("project_id"))
    content: list[dict[str, Any]] = []
    sections = ["striking_assessments", "approval_requests", "approvals_and_withdrawals"]
    assessments = store().read("striking_assessments", {"customer_id": customer_id, "pour_id": pour["id"]}, order="created_at")
    content.append({"type": "heading", "text": "Striking assessments", "level": 1})
    rows = []
    for a in assessments:
        inp = _loads(a.get("inputs_json"), {})
        rows.append([a["id"], a.get("status"), a.get("proposed_hours"), a.get("project_min_hours") or "none",
                     a.get("floor_hours"), a.get("h_hours"), a.get("strength_source"),
                     a.get("strength_at_striking_nmm2") or "not given", a.get("designer_required_nmm2") or "not given",
                     "yes" if a.get("strength_met") else "no", ", ".join(_loads(a.get("failed_checks_json"), [])) or "none",
                     a.get("strength_provenance_id") or "none", a.get("answer")])
    if rows:
        content.append({"type": "table", "headers": ["Assessment", "Status", "Proposed h", "Project min h", "Floor h", "H hours",
                                                      "Strength source", "fc N/mm2", "Designer fd", "Strength met", "Failed checks",
                                                      "Provenance id", "Answer"],
                        "rows": _safe_row(rows), "source": "formula 4"})
    else:
        content.append({"type": "paragraph", "text": "No striking assessment recorded."})
    content.append({"type": "heading", "text": "Approvals and withdrawals", "level": 2})
    reqs = store().read("approval_requests", {"customer_id": customer_id, "pour_id": pour["id"]}, order="created_at")
    apprs = store().read("approvals", {"customer_id": customer_id, "pour_id": pour["id"]}, order="created_at")
    if reqs:
        content.append({"type": "table", "headers": ["Request", "Reason", "Status", "Expires", "Decided by", "Same person", "Reference"],
                        "rows": _safe_row([[r["id"], r.get("reason"), r.get("status"), format_local(r.get("expires_at"), tz),
                                            r.get("decided_by") or "", bool(r.get("same_person")), r.get("reference") or ""]
                                           for r in reqs]), "source": "governance requests"})
    if apprs:
        content.append({"type": "table", "headers": ["Approval", "Status", "Reference", "Approved by", "Same person", "Withdrawn by", "Withdraw reason"],
                        "rows": _safe_row([[a["id"], a.get("status"), a.get("reference"), a.get("approved_by"),
                                            bool(a.get("same_person")), a.get("withdrawn_by") or "", a.get("withdraw_reason") or ""]
                                           for a in apprs]), "source": "approvals"})
    if not reqs and not apprs:
        content.append({"type": "paragraph", "text": "No approval requested."})
    return f"Pour {pour.get('element_name')} striking assessment", content, sections


def build_inspection_document(customer_id: str, ir: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = _project_tz(ir.get("project_id"))
    content: list[dict[str, Any]] = []
    sections = ["overview", "checks", "points_and_criteria", "result_history", "evidence"]
    content.append({"type": "heading", "text": f"Inspection request {ir.get('ir_number')}", "level": 1})
    content.append({"type": "table", "headers": ["Field", "Value"], "rows": _safe_row([
        ["Activity", ir.get("activity")], ["Location", ir.get("location")], ["Drawing", ir.get("drawing_ref")],
        ["Specification", ir.get("spec_ref")], ["Requested", format_local(ir.get("requested_at"), tz)],
        ["Signatory", ir.get("signatory")], ["Status", ir.get("status")],
        ["Notice hours", ir.get("notice_hours")], ["Required notice hours", ir.get("required_notice_hours")],
        ["Structural hold point", bool(ir.get("structural_hold_point"))],
        ["Criteria ready", "yes" if ir.get("criteria_ready") else "no"],
    ]), "source": "inspection request"})
    content.append({"type": "heading", "text": "Checks", "level": 2})
    content.append({"type": "bullets", "items": _loads(ir.get("checks_json"), []) or ["No checks listed"]})
    content.append({"type": "heading", "text": "Inspection points and quoted criteria", "level": 2})
    points = _loads(ir.get("points_json"), [])
    content.append({"type": "table", "headers": ["Description", "Type", "Acceptance criterion"],
                    "rows": _safe_row([[p.get("description"), p.get("point_type"), p.get("criterion")] for p in points])
                    if points else _safe_row([["No points listed", "-", "-"]]), "source": "inspection and test plan"})
    content.append({"type": "heading", "text": "Result history", "level": 2})
    results = store().read("inspection_results", {"customer_id": customer_id, "ir_id": ir["id"]}, order="recorded_at")
    if results:
        content.append({"type": "table", "headers": ["Result", "Condition note", "Reason", "Recorded by", "Recorded at", "NCR"],
                        "rows": _safe_row([[r.get("result"), r.get("condition_note") or "", r.get("reason") or "",
                                            r.get("recorded_by"), format_local(r.get("recorded_at"), tz), r.get("ncr_id") or ""]
                                           for r in results]), "source": "inspection results"})
    else:
        content.append({"type": "paragraph", "text": "No result recorded."})
    content.append({"type": "heading", "text": "Evidence", "level": 2})
    content.append({"type": "bullets", "items": _evidence_bullets(customer_id, "inspection_request", ir["id"])})
    return f"Inspection request {ir.get('ir_number')}", content, sections


def build_ncr_document(customer_id: str, ncr: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = _project_tz(ncr.get("project_id"))
    content: list[dict[str, Any]] = []
    sections = ["overview", "status_history", "approvals_and_dispositions", "recurrence_risk",
                "corrections", "evidence"]
    content.append({"type": "heading", "text": f"Non-conformance {ncr.get('ncr_number')}", "level": 1})
    content.append({"type": "table", "headers": ["Field", "Value"], "rows": _safe_row([
        ["Location", ncr.get("location")], ["Requirement quoted", ncr.get("requirement_quoted")],
        ["Observation date", ncr.get("observation_date")], ["Observation", ncr.get("observation_text")],
        ["Defect type", ncr.get("defect_type")], ["Work type", ncr.get("work_type")],
        ["Supplier", ncr.get("supplier_name")], ["Severity", ncr.get("severity")],
        ["Required action", ncr.get("required_action")], ["Status", ncr.get("status")],
        ["Disposition", ncr.get("disposition") or "not set"], ["Client waiver reference", ncr.get("client_waiver_reference") or "none"],
        ["Possible cause (hypothesis only)", ncr.get("possible_cause") or "not stated"],
        ["Verification record", ncr.get("verification_record") or "not recorded"],
        ["Closed at", format_local(ncr.get("closed_at"), tz) if ncr.get("closed_at") else "not closed"],
    ]), "source": "non-conformance record"})
    content.append({"type": "heading", "text": "Status history", "level": 2})
    trans = store().read("ncr_transitions", {"customer_id": customer_id, "ncr_id": ncr["id"]}, order="created_at")
    if trans:
        content.append({"type": "table", "headers": ["From", "To", "Note", "Disposition", "Actor", "Role", "Same person", "At"],
                        "rows": _safe_row([[t.get("from_status"), t.get("to_status"), t.get("note"), t.get("disposition") or "",
                                            t.get("actor_id"), t.get("actor_role"), bool(t.get("same_person")),
                                            format_local(t.get("created_at"), tz)] for t in trans]),
                        "source": "status transitions"})
    else:
        content.append({"type": "paragraph", "text": "No transitions recorded."})
    content.append({"type": "heading", "text": "Approvals and dispositions", "level": 2})
    approvals = [t for t in trans if t.get("to_status") in ("DISPOSITION REVIEWED", "APPROVED", "CLOSED")]
    if approvals:
        content.append({"type": "table", "headers": ["Step", "Note", "Actor", "Role", "Same person"],
                        "rows": _safe_row([[t.get("to_status"), t.get("note"), t.get("actor_id"), t.get("actor_role"),
                                            bool(t.get("same_person"))] for t in approvals]), "source": "approval history"})
    else:
        content.append({"type": "paragraph", "text": "No approval recorded yet."})
    from .recurrence import risk_for_ncr
    risk = risk_for_ncr(ncr)
    content.append({"type": "heading", "text": "Recurrence risk", "level": 2})
    if risk:
        content.append({"type": "paragraph", "text": f"Repeat risk: {risk['occurrence_count']} occurrences of {risk['defect_type']} "
                                                      f"(work type {risk['work_type']}, supplier {risk['supplier_name']}): "
                                                      + ", ".join(risk["ncr_ids"])})
    else:
        content.append({"type": "paragraph", "text": "No recurrence risk recorded."})
    content.append({"type": "heading", "text": "Corrections", "level": 2})
    corrs = store().read("ncr_corrections", {"customer_id": customer_id, "ncr_id": ncr["id"]}, order="created_at")
    if corrs:
        content.append({"type": "table", "headers": ["Field", "Previous", "New", "Reason", "Corrected at"],
                        "rows": _safe_row([[c.get("field_name"), c.get("previous_value"), c.get("new_value"), c.get("reason"),
                                            format_local(c.get("created_at"), tz)] for c in corrs]), "source": "corrections"})
    else:
        content.append({"type": "paragraph", "text": "No corrections recorded."})
    content.append({"type": "heading", "text": "Evidence", "level": 2})
    content.append({"type": "bullets", "items": _evidence_bullets(customer_id, "nonconformance", ncr["id"])})
    return f"Non-conformance {ncr.get('ncr_number')}", content, sections


def build_diary_document(customer_id: str, diary: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = _project_tz(diary.get("project_id"))
    content: list[dict[str, Any]] = []
    sections = ["headings", "delays", "confirmations", "corrections", "evidence", "over_temperature_holds"]
    content.append({"type": "heading", "text": "Daily pour diary", "level": 1})
    content.append({"type": "table", "headers": ["Field", "Entry"], "rows": _safe_row([
        ["Project", diary.get("project_id")], ["Site", diary.get("site_name")], ["Date", diary.get("diary_date")],
        ["Status", diary.get("status")], ["Weather", diary.get("weather")],
        ["Labour and plant", diary.get("labour_and_plant")], ["Activities", diary.get("activities")],
        ["Deliveries", diary.get("deliveries")], ["Instructions", diary.get("instructions")],
        ["Visitors", diary.get("visitors")], ["Incidents", diary.get("incidents")],
        ["Closed at", format_local(diary.get("closed_at"), tz) if diary.get("closed_at") else "not closed"],
        ["Close note", diary.get("close_note") or ""],
    ]), "source": "daily diary"})
    content.append({"type": "heading", "text": "Delays", "level": 2})
    delays = _loads(diary.get("delays_json"), [])
    if delays:
        content.append({"type": "table", "headers": ["Delay", "Reported by"],
                        "rows": _safe_row([[d.get("description"), d.get("reported_by")] for d in delays]), "source": "diary delays"})
    else:
        content.append({"type": "paragraph", "text": "No delays recorded."})
    content.append({"type": "heading", "text": "Things to confirm and answers", "level": 2})
    items = _loads(diary.get("things_to_confirm_json"), [])
    confs = store().read("diary_confirmations", {"customer_id": customer_id, "diary_id": diary["id"]}, order="created_at")
    if items:
        content.append({"type": "bullets", "items": items})
    if confs:
        content.append({"type": "table", "headers": ["Item", "Answer", "Answered on", "Answered by"],
                        "rows": _safe_row([[c.get("item"), c.get("answer"), c.get("answered_on"), c.get("answered_by")]
                                           for c in confs]), "source": "confirmations"})
    content.append({"type": "heading", "text": "Corrections", "level": 2})
    corrs = store().read("diary_corrections", {"customer_id": customer_id, "diary_id": diary["id"]}, order="created_at")
    if corrs:
        content.append({"type": "table", "headers": ["Field", "Previous", "New", "Reason", "At"],
                        "rows": _safe_row([[c.get("field_name"), c.get("previous_value"), c.get("new_value"), c.get("reason"),
                                            format_local(c.get("created_at"), tz)] for c in corrs]), "source": "corrections"})
    else:
        content.append({"type": "paragraph", "text": "No corrections recorded."})
    content.append({"type": "heading", "text": "Evidence", "level": 2})
    content.append({"type": "bullets", "items": _evidence_bullets(customer_id, "diary", diary["id"])})
    content.append({"type": "heading", "text": "Over-temperature holds and decisions", "level": 2})
    holds = _temperature_hold_rows(customer_id, diary.get("project_id"))
    if holds:
        content.append({"type": "table", "headers": ["Exceedance", "Pour", "Arrival C", "Limit C", "Limit source", "Status",
                                                      "Authorised role", "Decision", "Decider", "Reason", "Reference", "Same person"],
                        "rows": holds, "source": "temperature exceedance records"})
    else:
        content.append({"type": "paragraph", "text": "No over-temperature hold recorded for this site's pours."})
    return f"Daily diary {diary.get('site_name')} {diary.get('diary_date')}", content, sections


def _latest_acceptance_status(customer_id: str, pour_id: Optional[str]) -> Optional[str]:
    if not pour_id:
        return None
    rows = store().read("strength_acceptances", {"customer_id": customer_id, "pour_id": pour_id}, order="created_at")
    return rows[-1].get("status") if rows else None


def build_cylinder_register_document(customer_id: str, project: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[str]]:
    tz = (project or {}).get("timezone") or ""
    content: list[dict[str, Any]] = []
    sections = ["cylinder_tests", "acceptance_status"]
    tests = [t for t in store().read("cylinder_tests", {"customer_id": customer_id, "project_id": project["id"]})
             if not t.get("is_superseded")]
    tests.sort(key=lambda t: (str(t.get("sampling_date") or ""), t.get("created_at") or ""))
    content.append({"type": "heading", "text": "Cylinder strength test register", "level": 1})
    rows = []
    for t in tests:
        specimens = _loads(t.get("specimens_json"), [])
        heights = ", ".join(str(s.get("height_mm")) for s in specimens)
        rows.append([t["id"], t.get("pour_id"), t.get("grade"), t.get("sampling_date"), t.get("age_days"),
                     t.get("specimen_count"), heights, t.get("average_strength_nmm2"),
                     "yes" if t.get("diameter_default_used") else "no", "yes" if t.get("height_default_used") else "no",
                     _latest_acceptance_status(customer_id, t.get("pour_id")) or "not assessed"])
    if rows:
        content.append({"type": "table", "headers": ["Test", "Pour", "Grade", "Sampling date", "Age days", "Specimens",
                                                      "Heights mm", "Average N/mm2", "Diameter default", "Height default", "Acceptance"],
                        "rows": _safe_row(rows), "source": "cylinder tests (formula 5/6)"})
    else:
        content.append({"type": "paragraph", "text": "No cylinder tests recorded for this project."})
    return f"Cylinder test register - {project.get('name')}", content, sections
