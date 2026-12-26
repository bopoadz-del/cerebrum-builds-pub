"""End-to-end domain chains: each test follows several people and several records from the rules' words."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest


def _local_today(tz_name: str = "Europe/London") -> date:
    return datetime.now(ZoneInfo(tz_name)).date()


def _strength_load(strength: float, diameter_mm: float = 150.0) -> float:
    area = math.pi / 4 * diameter_mm * diameter_mm
    return round(strength * area / 1000.0, 3)


def _parse_export(data: dict, fmt: str):
    raw = base64.b64decode(data["content_base64"])
    assert hashlib.sha256(raw).hexdigest() == data["sha256"]
    assert len(raw) == data["size_bytes"] and len(raw) > 0
    if fmt == "docx":
        from docx import Document
        return raw, Document(io.BytesIO(raw))
    if fmt == "xlsx":
        from openpyxl import load_workbook
        return raw, load_workbook(io.BytesIO(raw))
    from pypdf import PdfReader
    return raw, PdfReader(io.BytesIO(raw))


def _docx_text(document) -> str:
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_project_routes_create_idempotent_seed_authority_documents_and_settings(world):
    p1, p2 = world.project_id, world.project2_id
    listing = world.ok(world.get("/api/projects", who="admin"))
    ids = {p["project_id"] for p in listing["projects"]}
    assert p1 in ids and p2 in ids and listing["count"] >= 2
    second_list = world.ok(world.get("/api/projects", who="second"))
    assert [p["project_id"] for p in second_list["projects"]] == [world.second_project_id]

    read = world.ok(world.get(f"/api/projects/{p2}", who="admin"))
    assert read["name"] == "Harbour Annex" and read["timezone"] == "Europe/London"
    assert read["spec_reference"] == "Project Specification Rev 4"
    assert read["formula_settings_count"] == 0
    assert "authorised_exceedance_role" in read and "authorised_exceedance_role_source" in read
    # another customer's project is invisible (404)
    assert world.get(f"/api/projects/{p2}", who="second").status_code == 404

    # Creating a project (with an idempotency key) seeds the three authority files into its document library.
    key = f"proj-{uuid.uuid4().hex}"
    created = world.ok(world.post("/api/projects", who="admin",
                                  json={"name": "Seeded Project", "site_name": "Seeded Site",
                                        "timezone": "UTC", "idempotency_key": key}))
    repeat = world.ok(world.post("/api/projects", who="admin",
                                 json={"name": "Seeded Project", "site_name": "Seeded Site",
                                       "timezone": "UTC", "idempotency_key": key}))
    assert repeat["project_id"] == created["project_id"]
    docs = world.ok(world.get(f"/api/projects/{created['project_id']}/documents", who="admin"))
    authority = [d for d in docs["documents"] if d.get("is_authority_file")]
    assert len(authority) == 3
    names = {d.get("authority_name") or d.get("title") for d in authority}
    for expected in ("1_TEACHING_CONCRETE_POURS.md", "2_ENCODED_DATA_CONCRETE_POURS.md",
                     "3_FORMULAS_CONCRETE_POURS.md"):
        assert any(expected in (n or "") for n in names)
    assert world.post("/api/projects", who="contractor",
                      json={"name": "X", "site_name": "Y", "timezone": "UTC"}).status_code == 403
    missing = world.post("/api/projects", who="admin", json={"name": "Only name"})
    assert missing.status_code == 422 and missing.json()["field"] == "site_name"

    # Project settings read shows effective values and no overrides on the untouched project.
    settings = world.ok(world.get(f"/api/projects/{p2}/settings", who="admin"))
    assert settings["overrides"] == []
    eff = settings["effective_settings"]
    assert eff["striking_floor_hours"]["value"] == 12 and eff["striking_floor_hours"]["from"] == "builtin"
    assert eff["mass_diff_limit_c"]["value"] == 20

    # Exceedance authority: must name the role and the document clause; UNKNOWN is refused.
    bad_role = world.post(f"/api/projects/{p2}/exceedance-authority", who="admin",
                          json={"authorised_role": "site_manager", "source_document": "Spec 16"})
    assert bad_role.status_code == 422 and bad_role.json()["field"] == "authorised_role"
    unknown_source = world.post(f"/api/projects/{p2}/exceedance-authority", who="admin",
                                json={"authorised_role": "client_representative", "source_document": "UNKNOWN"})
    assert unknown_source.status_code == 422 and unknown_source.json()["field"] == "source_document"
    missing_source = world.post(f"/api/projects/{p2}/exceedance-authority", who="admin",
                                json={"authorised_role": "client_representative"})
    assert missing_source.status_code == 422 and missing_source.json()["field"] == "source_document"
    set_role = world.ok(world.post(f"/api/projects/{p2}/exceedance-authority", who="admin",
                                   json={"authorised_role": "client_representative",
                                         "source_document": "Project Specification Section 16.2.4"}))
    assert set_role["authorised_role"] == "client_representative" and set_role["set_by"]
    project_after = world.ok(world.get(f"/api/projects/{p2}", who="admin"))
    assert project_after["authorised_exceedance_role"] == "client_representative"
    assert project_after["authorised_exceedance_role_source"] == "Project Specification Section 16.2.4"
    assert world.get(f"/api/projects/{p2}", who="contractor").status_code == 200


def test_limits_admin_read_is_admin_only_and_shows_current_timezone(world):
    assert world.get("/api/admin/settings/limits", who="contractor").status_code == 403
    got = world.ok(world.get("/api/admin/settings/limits", who="admin"))
    assert got["current_timezone"] == "UTC"
    assert set(got["settings"]) >= {"striking_floor_hours", "striking_floor_special_hours",
                                    "striking_surface_min_nmm2", "maturity_datum_c", "maturity_reference_c",
                                    "maturity_a_days", "maturity_b", "mass_core_limit_c", "mass_diff_limit_c",
                                    "volume_minor_percent", "volume_major_percent", "acceptance_single_delta",
                                    "acceptance_single_ratio", "acceptance_age_days"}
    assert got["settings"]["striking_floor_hours"]["value"] == 12
    assert got["settings"]["striking_floor_special_hours"]["value"] == 8
    assert got["settings"]["striking_surface_min_nmm2"]["value"] == 3
    assert got["settings"]["maturity_datum_c"]["value"] == -10
    assert got["settings"]["maturity_reference_c"]["value"] == 20
    assert got["settings"]["maturity_a_days"]["value"] == 4
    assert got["settings"]["maturity_b"]["value"] == 0.85
    assert got["settings"]["mass_core_limit_c"]["value"] == 70
    assert got["settings"]["mass_diff_limit_c"]["value"] == 20
    assert got["settings"]["acceptance_single_delta"]["value"] == 3.5
    assert got["settings"]["acceptance_single_ratio"]["value"] == 0.9
    assert got["settings"]["acceptance_age_days"]["value"] == 28
    assert isinstance(got["versions"], list)


def test_defect_table_admin_route_versions_and_drives_ncr_severity(world):
    assert world.post("/api/admin/settings/defect-table", who="contractor",
                      json={"defect_name": "X", "severity": "Major", "action": "a", "source": "s"}).status_code == 403
    bad_severity = world.post("/api/admin/settings/defect-table", who="admin",
                              json={"defect_name": "Shear crack", "severity": "Huge", "action": "a", "source": "s"})
    assert bad_severity.status_code == 422 and bad_severity.json()["field"] == "severity"
    missing_source = world.post("/api/admin/settings/defect-table", who="admin",
                                json={"defect_name": "Shear crack", "severity": "Major", "action": "a"})
    assert missing_source.status_code == 422 and missing_source.json()["field"] == "source"
    first = world.ok(world.post("/api/admin/settings/defect-table", who="admin",
                                json={"defect_name": "Shear crack", "severity": "Major",
                                      "action": "Repair before the next pour; record it with photos",
                                      "source": "Site instruction 12"}))
    assert first["version"] == 1
    second = world.ok(world.post("/api/admin/settings/defect-table", who="admin",
                                 json={"defect_name": "Shear crack", "severity": "Critical",
                                       "action": "Stop work in the area; the Engineer reviews before anything goes on",
                                       "source": "Site instruction 13"}))
    assert second["version"] == 2

    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    ncr = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "Level 1 grid A", "requirement_quoted": "No shear cracking",
        "observation_date": _local_today().isoformat(), "observation_text": "Shear crack seen after stripping",
        "defect_type": "Shear crack", "work_type": "Wall", "supplier_name": "Supplier S1"}))
    assert ncr["severity"] == "Critical"
    assert "Stop work" in ncr["required_action"]
    unknown_defect = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "Level 1", "requirement_quoted": "Sound concrete",
        "observation_date": _local_today().isoformat(), "observation_text": "Something odd",
        "defect_type": "Unlisted defect name", "work_type": "Wall", "supplier_name": "Supplier S2"}))
    assert unknown_defect["severity"] == "UNKNOWN" and unknown_defect["required_action"] == "UNKNOWN"


def test_inspection_request_numbering_notice_unknown_criterion_and_corrections(world):
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")

    # Standard notice is at least 24 hours; a structural hold point needs at least 48 hours.
    too_late = world.post(f"/api/pours/{pour['pour_id']}/inspection-requests", who="contractor", json={
        "activity": "Pour wall", "location": "L1", "drawing_ref": "S-101", "spec_ref": "Spec",
        "requested_at": world.future_iso(20), "checks": ["cover"], "signatory": "Engineer",
        "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}]})
    assert too_late.status_code == 422 and too_late.json()["field"] == "requested_at"
    assert "24" in too_late.json()["detail"]
    structural_short = world.post(f"/api/pours/{pour['pour_id']}/inspection-requests", who="contractor", json={
        "activity": "Pour wall", "location": "L1", "drawing_ref": "S-101", "spec_ref": "Spec",
        "requested_at": world.future_iso(30), "checks": ["cover"], "signatory": "Engineer",
        "structural_hold_point": True,
        "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}]})
    assert structural_short.status_code == 422 and structural_short.json()["field"] == "requested_at"
    assert "48" in structural_short.json()["detail"]
    structural_ok = world.create_ir(pour["pour_id"], who="contractor", requested_at=world.future_iso(50),
                                    structural=True)

    assert structural_ok["required_notice_hours"] == 48
    assert structural_ok["notice_hours"] >= 49
    assert re.fullmatch(r"IR-\d{4}", structural_ok["ir_number"])
    assert structural_ok["pour_held"] is True
    assert world.ok(world.get(f"/api/pours/{pour['pour_id']}", who="contractor"))["status"] == "held"

    # Missing or malformed points/checks are refused by field; nothing partial is stored.
    missing_points = world.post(f"/api/pours/{pour['pour_id']}/inspection-requests", who="contractor", json={
        "activity": "Pour", "location": "L1", "drawing_ref": "S", "spec_ref": "Spec",
        "requested_at": world.future_iso(72), "checks": ["cover"], "signatory": "Eng"})
    assert missing_points.status_code == 422 and missing_points.json()["field"] == "points"
    bad_point = world.post(f"/api/pours/{pour['pour_id']}/inspection-requests", who="contractor", json={
        "activity": "Pour", "location": "L1", "drawing_ref": "S", "spec_ref": "Spec",
        "requested_at": world.future_iso(72), "checks": ["cover"], "signatory": "Eng",
        "points": [{"description": "Cover", "point_type": "guess", "criterion": "40 mm"}]})
    assert bad_point.status_code == 422 and bad_point.json()["field"] == "points"
    bad_checks = world.post(f"/api/pours/{pour['pour_id']}/inspection-requests", who="contractor", json={
        "activity": "Pour", "location": "L1", "drawing_ref": "S", "spec_ref": "Spec",
        "requested_at": world.future_iso(72), "checks": [], "signatory": "Eng",
        "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}]})
    assert bad_checks.status_code == 422 and bad_checks.json()["field"] == "checks"

    # A hold point with criterion UNKNOWN is marked UNKNOWN, never given a value, and never passed.
    unknown_ir = world.create_ir(pour["pour_id"], who="contractor", requested_at=world.future_iso(72),
                                 points=[{"description": "Void check under wall", "point_type": "hold",
                                          "criterion": "UNKNOWN"},
                                         {"description": "Slump witness", "point_type": "witness",
                                          "criterion": "Slump as mix design"}])
    assert unknown_ir["criteria_ready"] is False
    number_first = int(structural_ok["ir_number"][3:])
    number_second = int(unknown_ir["ir_number"][3:])
    assert number_second > number_first

    read_unknown = world.ok(world.get(f"/api/inspection-requests/{unknown_ir['ir_id']}", who="contractor"))
    assert read_unknown["points"][0]["criterion"] == "UNKNOWN"
    assert read_unknown["pour_blocked"] is True
    assert read_unknown["notice_hours"] >= 24 and read_unknown["required_notice_hours"] == 24
    assert world.ok(world.get(f"/api/pours/{pour['pour_id']}", who="contractor"))["status"] == "held"

    # Contractors do not record the inspection result; the supervising engineer does.
    assert world.post(f"/api/inspection-requests/{unknown_ir['ir_id']}/result", who="contractor",
                      json={"result": "ACCEPTED"}).status_code == 403
    # ACCEPTED cannot be recorded while a hold point's criterion is UNKNOWN.
    unknown_pass = world.post(f"/api/inspection-requests/{unknown_ir['ir_id']}/result", who="engineer",
                              json={"result": "ACCEPTED"})
    assert unknown_pass.status_code == 409
    assert "UNKNOWN" in unknown_pass.json()["detail"]
    assert world.ok(world.get(f"/api/inspection-requests/{unknown_ir['ir_id']}", who="engineer"))["status"] == "submitted"

    # Correct the point criterion with a reason; old value stays in the correction history; readiness re-runs.
    fixed = world.ok(world.post(f"/api/inspection-requests/{unknown_ir['ir_id']}/corrections", who="contractor",
                                json={"field_name": "points", "corrected_value": [
                                    {"description": "Void check under wall", "point_type": "hold",
                                     "criterion": "No voids or honeycombing on the exposed face as ITP clause 7"}],
                                    "reason": "ITP clause 7 located after review"}))
    assert fixed["criteria_ready"] is True
    assert fixed["previous_value"][0]["criterion"] == "UNKNOWN"
    assert fixed["new_value"][0]["criterion"].startswith("No voids")
    read_fixed = world.ok(world.get(f"/api/inspection-requests/{unknown_ir['ir_id']}", who="contractor"))
    assert read_fixed["criteria_ready"] if "criteria_ready" in read_fixed else True
    assert len(read_fixed["corrections"]) >= 1
    assert read_fixed["corrections"][0]["field_name"] == "points" and read_fixed["corrections"][0]["reason"]

    accepted = world.record_result(unknown_ir["ir_id"], "ACCEPTED", who="engineer")
    assert accepted["hold_released"] is True
    assert accepted["pour_status"] == "planned"
    assert accepted["notices_raised"] >= 1
    read_accepted = world.ok(world.get(f"/api/inspection-requests/{unknown_ir['ir_id']}", who="contractor"))
    assert read_accepted["result"]["result"] == "ACCEPTED"
    assert read_accepted["hold_released"] is True and read_accepted["pour_blocked"] is False
    assert world.ok(world.get(f"/api/pours/{pour['pour_id']}", who="contractor"))["hold_reason"] is None

    # Value corrections: requested_at may never shorten the notice already given; other fields allowed with reason.
    long_ir = world.create_ir(pour["pour_id"], who="contractor", requested_at=world.future_iso(96))
    shorten = world.post(f"/api/inspection-requests/{long_ir['ir_id']}/corrections", who="contractor",
                         json={"field_name": "requested_at", "corrected_value": world.future_iso(48),
                               "reason": "try to shorten"})
    assert shorten.status_code == 422 and shorten.json()["field"] == "corrected_value"
    lengthen = world.ok(world.post(f"/api/inspection-requests/{long_ir['ir_id']}/corrections", who="contractor",
                                   json={"field_name": "requested_at", "corrected_value": world.future_iso(120),
                                         "reason": "crane slot moved"}))
    assert lengthen["notice_hours"] > 96
    renamed = world.ok(world.post(f"/api/inspection-requests/{long_ir['ir_id']}/corrections", who="contractor",
                                  json={"field_name": "activity", "corrected_value": "Pour wall and starter",
                                        "reason": "scope clarified"}))
    assert renamed["previous_value"] == "Concrete pour" and renamed["new_value"] == "Pour wall and starter"
    bad_field = world.post(f"/api/inspection-requests/{long_ir['ir_id']}/corrections", who="contractor",
                           json={"field_name": "nope", "corrected_value": 1, "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json()["field"] == "field_name"
    no_reason = world.post(f"/api/inspection-requests/{long_ir['ir_id']}/corrections", who="contractor",
                           json={"field_name": "activity", "corrected_value": "X"})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"

    # A structural flag cannot be added if the notice already given is shorter than 48 hours.
    short_ir = world.create_ir(pour["pour_id"], who="contractor", requested_at=world.future_iso(30))
    flag = world.post(f"/api/inspection-requests/{short_ir['ir_id']}/corrections", who="contractor",
                      json={"field_name": "structural_hold_point", "corrected_value": True,
                            "reason": "engineer says structural"})
    assert flag.status_code == 422 and flag.json()["field"] == "corrected_value"


def test_inspection_results_conditional_rejected_corrections_and_hold_release(world):
    p2 = world.project2_id

    # CONDITIONAL: requires the condition written into the NCR; the pour stays held.
    pour = world.plan_pour(p2, who="contractor")
    ir = world.create_ir(pour["pour_id"], who="contractor")
    missing_condition = world.post(f"/api/inspection-requests/{ir['ir_id']}/result", who="engineer",
                                   json={"result": "CONDITIONAL"})
    assert missing_condition.status_code == 422 and missing_condition.json()["field"] == "condition_note"
    conditional = world.record_result(ir["ir_id"], "CONDITIONAL", who="engineer",
                                      condition_note="Make good cover to 40 mm before pouring")
    assert conditional["hold_released"] is False
    assert conditional["ncr_id"]
    assert conditional["pour_status"] == "held"
    ncr = world.ok(world.get(f"/api/nonconformances/{conditional['ncr_id']}", who="contractor"))
    assert ncr["pour_id"] == pour["pour_id"]
    assert "Make good cover to 40 mm" in ncr["observation_text"]
    assert ncr["status"] == "RAISED"
    read_ir = world.ok(world.get(f"/api/inspection-requests/{ir['ir_id']}", who="contractor"))
    assert read_ir["status"] == "CONDITIONAL" and read_ir["hold_released"] is False
    assert len(read_ir["result_history"]) == 1
    start_blocked = world.post(f"/api/pours/{pour['pour_id']}/start", who="contractor",
                               json={"started_at": world.now_iso()})
    assert start_blocked.status_code == 409
    second_result = world.post(f"/api/inspection-requests/{ir['ir_id']}/result", who="engineer",
                               json={"result": "ACCEPTED"})
    assert second_result.status_code == 409

    # A result entered wrong is corrected by a new recorded result with a reason; the old stays visible.
    no_reason = world.post(f"/api/inspection-requests/{ir['ir_id']}/correct-result", who="engineer",
                           json={"result": "ACCEPTED"})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"
    bad_value = world.post(f"/api/inspection-requests/{ir['ir_id']}/correct-result", who="engineer",
                           json={"result": "MAYBE", "reason": "x"})
    assert bad_value.status_code == 422 and bad_value.json()["field"] == "result"
    corrected = world.ok(world.post(f"/api/inspection-requests/{ir['ir_id']}/correct-result", who="engineer",
                                    json={"result": "ACCEPTED", "reason": "Re-inspection found cover compliant"}))
    assert corrected["previous_result_id"] == conditional["result_id"]
    assert corrected["new_result_id"] != conditional["result_id"]
    assert corrected["ir_status"] == "ACCEPTED" and corrected["history_count"] == 2
    assert corrected["notices_raised"] >= 1
    read_after = world.ok(world.get(f"/api/inspection-requests/{ir['ir_id']}", who="contractor"))
    assert read_after["result"]["result"] == "ACCEPTED" and read_after["hold_released"] is True
    assert len(read_after["result_history"]) == 2
    old_result = [r for r in read_after["result_history"] if r["result_id"] == conditional["result_id"]][0]
    assert old_result["result"] == "CONDITIONAL" and old_result["condition_note"]
    superseded_ncr = world.ok(world.get(f"/api/nonconformances/{conditional['ncr_id']}", who="contractor"))
    assert superseded_ncr["status"] == "CLOSED"
    assert "Superseded" in (superseded_ncr["verification_record"] or "")

    # REJECTED: records an NCR, keeps the rejected request visible and the contractor sends a new one.
    pour2 = world.plan_pour(p2, who="contractor")
    ir2 = world.create_ir(pour2["pour_id"], who="contractor")
    rejected = world.record_result(ir2["ir_id"], "REJECTED", who="engineer", reason="cover too small")
    assert rejected["hold_released"] is False and rejected["ncr_id"]
    assert world.ok(world.get(f"/api/pours/{pour2['pour_id']}", who="contractor"))["status"] == "held"
    read_rejected = world.ok(world.get(f"/api/inspection-requests/{ir2['ir_id']}", who="contractor"))
    assert read_rejected["status"] == "REJECTED" and read_rejected["result"]["reason"] == "cover too small"
    second_ir = world.create_ir(pour2["pour_id"], who="contractor")
    assert int(second_ir["ir_number"][3:]) == int(ir2["ir_number"][3:]) + 1
    released = world.record_result(second_ir["ir_id"], "ACCEPTED", who="engineer")
    assert released["hold_released"] is True
    assert world.ok(world.get(f"/api/inspection-requests/{ir2['ir_id']}", who="contractor"))["status"] == "REJECTED"

    # Evidence used for a result can be opened as uploaded and records that it was used.
    secret = f"inspection-sheet-{uuid.uuid4().hex}".encode()
    evidence = world.upload_evidence(f"/api/inspection-requests/{second_ir['ir_id']}", "contractor",
                                     content=secret, filename="inspection-sheet.txt", description="signed checklist",
                                     media_type="text/plain")
    fetched = world.get(f"/api/evidence/{evidence['evidence_id']}/file", who="engineer")
    assert fetched.status_code == 200 and fetched.content == secret
    # Marking used happens when a result is recorded; simulate a fresh IR and result with evidence attached first.
    pour3 = world.plan_pour(p2, who="contractor")
    ir3 = world.create_ir(pour3["pour_id"], who="contractor")
    ev3 = world.upload_evidence(f"/api/inspection-requests/{ir3['ir_id']}", "contractor",
                                content=f"sheet-{uuid.uuid4().hex}".encode(), filename="sheet.txt",
                                description="cover photo", media_type="text/plain")
    world.record_result(ir3["ir_id"], "ACCEPTED", who="engineer")
    used = world.ok(world.get(f"/api/evidence/{ev3['evidence_id']}", who="engineer"))
    assert used["used_before_count"] >= 1 and used["uploaded_by_name"] == "Cora Contractor"


def test_pour_start_finish_closeout_reopen_and_closed_rules(world):
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    pour_id = pour["pour_id"]

    # A pour stays held until an ACCEPTED result exists.
    blocked = world.post(f"/api/pours/{pour_id}/start", who="contractor", json={"started_at": world.now_iso()})
    assert blocked.status_code == 409
    ir = world.create_ir(pour_id, who="contractor")
    world.record_result(ir["ir_id"], "ACCEPTED", who="engineer")
    started = world.ok(world.post(f"/api/pours/{pour_id}/start", who="contractor",
                                 json={"started_at": world.now_iso()}))
    assert started["status"] == "in_progress"
    # Pressing start again is replay-safe, returning how the record stands.
    again = world.ok(world.post(f"/api/pours/{pour_id}/start", who="contractor",
                                json={"started_at": world.now_iso()}))
    assert again["status"] == "in_progress" and again["started_at"] == started["started_at"]

    # Closeout screen shows exactly which of the three conditions is missing.
    ready0 = world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="contractor"))
    assert ready0["can_close"] is False
    assert ready0["inspection_accepted"] is True
    assert ready0["strength_accepted"] is False
    assert "strength_accepted" in ready0["missing_conditions"]
    assert ready0["button_disabled_reason"] and "28-day strength" in ready0["button_disabled_reason"]
    refused_close = world.post(f"/api/pours/{pour_id}/close", who="engineer", json={"note": "closing"})
    assert refused_close.status_code == 409
    assert "strength_accepted" in refused_close.json()["detail"]

    # Finish the pour (minor volume deviation needs its reason asked for).
    finished = world.ok(world.post(f"/api/pours/{pour_id}/finish", who="contractor",
                                   json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2,
                                         "deviation_reason": "loss at pump"}))
    assert finished["deviation_grade"] == "minor" and finished["requires_reason"] is True

    # Three 28-day tests accepted (31.35, 27.90, 32.59) -> strength accepted.
    today = _local_today()
    world.ok(world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [
            {"age_days": 28, "sampling_date": (today - timedelta(days=30)).isoformat(), "specimens": [
                {"failure_load_kn": 560, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 548, "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": (today - timedelta(days=29)).isoformat(), "specimens": [
                {"failure_load_kn": 493, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 493, "diameter_mm": 150, "height_mm": 300}]},
            {"age_days": 28, "sampling_date": (today - timedelta(days=28)).isoformat(), "specimens": [
                {"failure_load_kn": 576, "diameter_mm": 150, "height_mm": 300},
                {"failure_load_kn": 576, "diameter_mm": 150, "height_mm": 300}]},
        ]}))
    acceptance = world.ok(world.post(f"/api/pours/{pour_id}/strength-acceptance", who="engineer", json={}))
    assert acceptance["status"] == "accepted" and acceptance["ncr_id"] is None

    ready1 = world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="contractor"))
    assert ready1["can_close"] is True and ready1["missing_conditions"] == []
    assert ready1["button_disabled_reason"] is None

    # Only the supervising engineer closes the pour.
    assert world.post(f"/api/pours/{pour_id}/close", who="contractor", json={"note": "done"}).status_code == 403
    missing_note = world.post(f"/api/pours/{pour_id}/close", who="engineer", json={})
    assert missing_note.status_code == 422 and missing_note.json()["field"] == "note"
    closed = world.ok(world.post(f"/api/pours/{pour_id}/close", who="engineer", json={"note": "closeout complete"}))
    assert closed["status"] == "closed" and closed["closed_by"] == world.engineer_id
    assert closed["same_person"] is False  # raised/scheduled by another person
    original_closure = closed["closeout_id"]

    # A closed pour takes no new work.
    assert world.post(f"/api/pours/{pour_id}/temperature-readings", who="contractor", json={
        "temperatures_c": [20], "duration_hours": [12], "recorded_at": world.now_iso()}).status_code == 409
    assert world.post(f"/api/pours/{pour_id}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": today.isoformat(), "specimens": [
            {"failure_load_kn": 560}, {"failure_load_kn": 548}]}]}).status_code == 409
    assert world.post(f"/api/pours/{pour_id}/inspection-requests", who="contractor", json={
        "activity": "New work", "location": "L1", "drawing_ref": "S-1", "spec_ref": "Spec",
        "requested_at": world.future_iso(72), "checks": ["cover"], "signatory": "Eng",
        "points": [{"description": "Cover", "point_type": "hold", "criterion": "40 mm"}]}).status_code == 409
    assert world.post(f"/api/pours/{pour_id}/start", who="contractor",
                      json={"started_at": world.now_iso()}).status_code == 409
    assert world.post(f"/api/pours/{pour_id}/finish", who="contractor",
                      json={"finished_at": world.now_iso(), "volume_poured_m3": 16.2}).status_code == 409
    assert world.post(f"/api/pours/{pour_id}/close", who="engineer", json={"note": "again"}).status_code == 409

    # A wrong value can still be put right after the record is locked, keeping the old value in history.
    fixed = world.ok(world.post(f"/api/pours/{pour_id}/corrections", who="engineer",
                                json={"field_name": "location", "corrected_value": "Level 1 grid A refiled",
                                      "reason": "grid label corrected"}))
    assert fixed["previous_value"] == "Level 1 grid A" and fixed["new_value"] == "Level 1 grid A refiled"
    assert world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))["location"] == "Level 1 grid A refiled"
    assert world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="contractor"))["can_close"] is False

    # Reopen: only a supervising engineer, with a reason; the old closure stays visible beside the new one.
    assert world.post(f"/api/pours/{pour_id}/reopen", who="contractor", json={"reason": "x"}).status_code == 403
    no_reason = world.post(f"/api/pours/{pour_id}/reopen", who="engineer", json={})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"
    reopened = world.ok(world.post(f"/api/pours/{pour_id}/reopen", who="engineer",
                                   json={"reason": "Post-pour inspection found a surface void"}))
    assert reopened["status"] == "finished"
    assert reopened["previous_closure_id"] == original_closure and reopened["reason"]
    read_reopened = world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))
    assert read_reopened["reopened_count"] == 1 and read_reopened["status"] == "finished"
    again_reopen = world.post(f"/api/pours/{pour_id}/reopen", who="engineer", json={"reason": "again"})
    assert again_reopen.status_code == 409

    # A new non-conformance raised afterwards keeps the pour from closing until it is closed.
    later_ncr = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour_id, "location": "Level 1 grid A refiled", "requirement_quoted": "Sound concrete surface",
        "observation_date": today.isoformat(), "observation_text": "Surface void after striking",
        "defect_type": "Void", "work_type": "Wall", "supplier_name": "Supplier Z"}))
    ready_ncr = world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="engineer"))
    assert ready_ncr["can_close"] is False and "all_ncrs_closed" in ready_ncr["missing_conditions"]
    assert world.post(f"/api/pours/{pour_id}/close", who="engineer", json={"note": "x"}).status_code == 409

    # Close the new NCR through its fixed statuses, then close the pour again; the new closure replaces the old.
    for target, who, extra in (
        ("ACKNOWLEDGED", "contractor", {"note": "seen"}),
        ("DISPOSITION PROPOSED", "contractor", {"note": "repair", "disposition": "REPAIR"}),
        ("DISPOSITION REVIEWED", "quality", {"note": "reviewed"}),
        ("APPROVED", "client", {"note": "approved"}),
        ("IMPLEMENTING", "contractor", {"note": "repairing"}),
        ("VERIFYING", "contractor", {"note": "done"}),
        ("CLOSED", "admin", {"note": "checked", "verification_record": "Repair inspected and accepted"}),
    ):
        world.ok(world.post(f"/api/nonconformances/{later_ncr['ncr_id']}/transition", who=who,
                            json={"target_status": target, **extra}))
    ready_again = world.ok(world.get(f"/api/pours/{pour_id}/closeout-readiness", who="engineer"))
    assert ready_again["can_close"] is True
    closed2 = world.ok(world.post(f"/api/pours/{pour_id}/close", who="engineer", json={"note": "re-closed"}))
    assert closed2["closeout_id"] != original_closure
    assert world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))["closure_id"] == closed2["closeout_id"]


def _transition(world, ncr_id, target, who, **extra):
    body = {"target_status": target, "note": extra.pop("note", f"step to {target}")}
    body.update(extra)
    return world.post(f"/api/nonconformances/{ncr_id}/transition", who=who, json=body)


def test_nonconformance_lifecycle_recurrence_corrections_and_waiver_uniqueness(world):
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    today = _local_today().isoformat()

    # Only the supervising engineer raises; required fields and dates are refused by name.
    assert world.post("/api/nonconformances", who="contractor", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "o", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"}).status_code == 403
    missing = world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "observation_date": today,
        "observation_text": "o", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"})
    assert missing.status_code == 422 and missing.json()["field"] == "requirement_quoted"
    future = world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r",
        "observation_date": (_local_today() + timedelta(days=1)).isoformat(),
        "observation_text": "o", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"})
    assert future.status_code == 422 and future.json()["field"] == "observation_date"
    # a pour of another customer is invisible
    other_pour = world.ok(world.post("/api/pours", who="second", json=world.pour_payload(world.second_project_id)))
    cross = world.post("/api/nonconformances", who="engineer", json={
        "pour_id": other_pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "o", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"})
    assert cross.status_code == 404

    # NCR numbering NCR-YYYY-001 per customer; two creations increment by one and keep the year prefix.
    first = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r1", "observation_date": today,
        "observation_text": "o1", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S1"}))
    second = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r2", "observation_date": today,
        "observation_text": "o2", "defect_type": "Void", "work_type": "Wall", "supplier_name": "S2"}))
    assert re.fullmatch(r"NCR-\d{4}-\d{3}", first["ncr_number"])
    year = first["ncr_number"].split("-")[1]
    assert second["ncr_number"].startswith(f"NCR-{year}-")
    assert int(second["ncr_number"].rsplit("-", 1)[1]) == int(first["ncr_number"].rsplit("-", 1)[1]) + 1

    # Recurrence risk: same defect on same work type or same supplier is recorded beside the new NCR.
    combo = uuid.uuid4().hex[:6]
    rec1 = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "first honeycomb", "defect_type": "Honeycombing",
        "work_type": f"Wall rec {combo}", "supplier_name": f"Supplier A {combo}"}))
    rec2 = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "second honeycomb", "defect_type": "Honeycombing",
        "work_type": f"Wall rec {combo}", "supplier_name": f"Supplier B {combo}"}))
    assert rec2["recurrence_risk_id"]
    read_rec2 = world.ok(world.get(f"/api/nonconformances/{rec2['ncr_id']}", who="contractor"))
    assert read_rec2["recurrence_count"] == 2
    assert read_rec2["recurrence_risk"]["risk_level"] == "Repeat risk"
    assert set(read_rec2["recurrence_risk"]["ncr_ids"]) >= {rec1["ncr_id"], rec2["ncr_id"]}
    rec3 = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "third honeycomb", "defect_type": "Honeycombing",
        "work_type": f"Wall rec {combo}", "supplier_name": f"Supplier C {combo}"}))
    read_rec3 = world.ok(world.get(f"/api/nonconformances/{rec3['ncr_id']}", who="contractor"))
    assert read_rec3["recurrence_count"] == 3 and read_rec3["recurrence_risk"]["risk_level"] == "High"
    unrelated = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r", "observation_date": today,
        "observation_text": "cold joint", "defect_type": "Cold joint",
        "work_type": f"Beam solo {combo}", "supplier_name": f"Solo supplier {combo}"}))
    assert unrelated["recurrence_risk_id"] is None

    # Evidence can be attached by id at creation and is shown on the NCR; it is marked used when the disposition is approved.
    ev_secret = f"ncr-photo-{uuid.uuid4().hex}".encode()
    ev = world.upload_evidence(f"/api/pours/{pour['pour_id']}", "contractor", content=ev_secret,
                               filename="void-1.jpg", description="photo of void")
    lifecycle = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "Level 2 grid B", "requirement_quoted": "No voids",
        "observation_date": today, "observation_text": "Void at construction joint",
        "defect_type": "Void", "work_type": "Slab", "supplier_name": "Supplier L",
        "evidence_file_ids": [ev["evidence_id"]]}))
    ncr_id = lifecycle["ncr_id"]
    read_life = world.ok(world.get(f"/api/nonconformances/{ncr_id}", who="contractor"))
    assert any(e["evidence_id"] == ev["evidence_id"] for e in read_life["evidence"])
    assert read_life["status"] == "RAISED" and len(read_life["status_history"]) == 1

    # Steps cannot be skipped; each step needs the role named in File 2.
    skip = _transition(world, ncr_id, "APPROVED", "client")
    assert skip.status_code == 409
    bad_target = _transition(world, ncr_id, "DONE", "contractor")
    assert bad_target.status_code == 422 and bad_target.json()["field"] == "target_status"
    no_note = world.post(f"/api/nonconformances/{ncr_id}/transition", who="contractor",
                         json={"target_status": "ACKNOWLEDGED"})
    assert no_note.status_code == 422 and no_note.json()["field"] == "note"
    ack = _transition(world, ncr_id, "ACKNOWLEDGED", "contractor", note="acknowledged on site")
    assert world.ok(ack)["status"] == "ACKNOWLEDGED"
    # pressing the same step again is replay-safe
    replay = world.ok(_transition(world, ncr_id, "ACKNOWLEDGED", "contractor", note="again"))
    assert replay["status"] == "ACKNOWLEDGED"

    wrong_role = _transition(world, ncr_id, "DISPOSITION PROPOSED", "quality", disposition="REPAIR")
    assert wrong_role.status_code == 403
    missing_disp = _transition(world, ncr_id, "DISPOSITION PROPOSED", "contractor")
    assert missing_disp.status_code == 422 and missing_disp.json()["field"] == "disposition"
    bad_disp = _transition(world, ncr_id, "DISPOSITION PROPOSED", "contractor", disposition="IGNORE")
    assert bad_disp.status_code == 422 and bad_disp.json()["field"] == "disposition"
    proposed = world.ok(_transition(world, ncr_id, "DISPOSITION PROPOSED", "contractor",
                                    disposition="REPAIR", note="break out and recast"))
    assert proposed["disposition"] == "REPAIR"
    # Notice to the quality manager that the review is due
    q_notes = world.ok(world.get("/api/notifications", who="quality"))["notices"]
    assert any("review due" in (n.get("subject") or "").lower() for n in q_notes)

    reviewed = world.ok(_transition(world, ncr_id, "DISPOSITION REVIEWED", "quality", note="repair method accepted"))
    assert reviewed["status"] == "DISPOSITION REVIEWED"
    assert _transition(world, ncr_id, "APPROVED", "quality").status_code == 403
    c_notes = world.ok(world.get("/api/notifications", who="client"))["notices"]
    assert any("awaiting approval" in (n.get("subject") or "").lower() for n in c_notes)
    approved = world.ok(_transition(world, ncr_id, "APPROVED", "client", note="client rep approves"))
    assert approved["status"] == "APPROVED"
    # Evidence is marked used when the disposition is approved.
    ev_used = world.ok(world.get(f"/api/evidence/{ev['evidence_id']}", who="contractor"))
    assert ev_used["used_before_count"] >= 1

    assert world.ok(_transition(world, ncr_id, "IMPLEMENTING", "contractor", note="repair started"))["status"] == "IMPLEMENTING"
    verifying = world.ok(_transition(world, ncr_id, "VERIFYING", "contractor", note="repair finished"))
    assert verifying["status"] == "VERIFYING"
    e_notes = world.ok(world.get("/api/notifications", who="engineer"))["notices"]
    assert any("ready to verify" in (n.get("subject") or "").lower() for n in e_notes)
    no_record = _transition(world, ncr_id, "CLOSED", "admin", note="close it")
    assert no_record.status_code == 422 and no_record.json()["field"] == "verification_record"
    # The engineer created this NCR and another supervising engineer exists (admin), so the creator cannot close it.
    creator_close = _transition(world, ncr_id, "CLOSED", "engineer", note="self close",
                                verification_record="checked")
    assert creator_close.status_code == 403
    closed = world.ok(_transition(world, ncr_id, "CLOSED", "admin", note="repair verified",
                                  verification_record="Repair inspected; void filled and passed tap test"))
    assert closed["status"] == "CLOSED" and closed["closed_at"]
    read_closed = world.ok(world.get(f"/api/nonconformances/{ncr_id}", who="contractor"))
    assert read_closed["status"] == "CLOSED"
    assert read_closed["verification_record"].startswith("Repair inspected")
    assert [h["to_status"] for h in read_closed["status_history"]] == [
        "RAISED", "ACKNOWLEDGED", "DISPOSITION PROPOSED", "DISPOSITION REVIEWED",
        "APPROVED", "IMPLEMENTING", "VERIFYING", "CLOSED"]
    assert any(h["to_status"] == "APPROVED" for h in read_closed["approval_history"])

    # Corrections keep old values and history; a disposition change after approval needs a new approval.
    fixed = world.ok(world.post(f"/api/nonconformances/{ncr_id}/corrections", who="contractor",
                                json={"field_name": "location", "corrected_value": "Level 2 grid B refiled",
                                      "reason": "grid reference typo"}))
    assert fixed["correction_id"] and fixed["ncr_id"] == ncr_id
    reapproval = world.ok(world.post(f"/api/nonconformances/{ncr_id}/corrections", who="contractor",
                                     json={"field_name": "disposition", "corrected_value": "USE_AS_IS",
                                           "reason": "engineer agreed use as is"}))
    assert reapproval["disposition_reapproval_required"] is True
    assert reapproval["status"] == "DISPOSITION REVIEWED"
    read_reapproval = world.ok(world.get(f"/api/nonconformances/{ncr_id}", who="contractor"))
    assert read_reapproval["status"] == "DISPOSITION REVIEWED"
    assert read_reapproval["disposition"] == "USE_AS_IS"
    assert len(read_reapproval["corrections"]) == 2
    assert read_reapproval["corrections"][0]["previous_value"] == "Level 2 grid B"
    assert read_reapproval["corrections"][0]["new_value"] == "Level 2 grid B refiled"
    assert read_reapproval["corrections"][1]["previous_value"] == "REPAIR"
    assert read_reapproval["corrections"][1]["new_value"] == "USE_AS_IS"
    bad_field = world.post(f"/api/nonconformances/{ncr_id}/corrections", who="contractor",
                           json={"field_name": "nope", "corrected_value": "x", "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json()["field"] == "field_name"
    no_reason = world.post(f"/api/nonconformances/{ncr_id}/corrections", who="contractor",
                           json={"field_name": "location", "corrected_value": "L3"})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"

    # Waiver reference belongs to one record of that customer; another customer may use the same reference.
    ncr_a = first["ncr_id"]
    ncr_b = second["ncr_id"]
    waiver = f"WAIVER-{uuid.uuid4().hex[:8]}"
    set_a = world.ok(world.post(f"/api/nonconformances/{ncr_a}/corrections", who="contractor",
                                json={"field_name": "client_waiver_reference", "corrected_value": waiver,
                                      "reason": "client waiver received"}))
    assert set_a["correction_id"]
    assert world.ok(world.get(f"/api/nonconformances/{ncr_a}", who="contractor"))["corrections"][-1]["new_value"] == waiver
    dup = world.post(f"/api/nonconformances/{ncr_b}/corrections", who="contractor",
                     json={"field_name": "client_waiver_reference", "corrected_value": waiver,
                           "reason": "same waiver on another record"})
    assert dup.status_code == 409 and dup.json()["field"] == "client_waiver_reference"
    # Second customer's own NCR may use the same waiver reference.
    other_pour2 = world.ok(world.post("/api/pours", who="second", json=world.pour_payload(world.second_project_id)))
    other_ncr = world.ok(world.post("/api/nonconformances", who="second", json={
        "pour_id": other_pour2["pour_id"], "location": "Other yard", "requirement_quoted": "r",
        "observation_date": today, "observation_text": "o", "defect_type": "Cold joint",
        "work_type": "Other", "supplier_name": "Other supplier"}))
    other_set = world.ok(world.post(f"/api/nonconformances/{other_ncr['ncr_id']}/corrections", who="second",
                                    json={"field_name": "client_waiver_reference", "corrected_value": waiver,
                                          "reason": "their own waiver"}))
    assert other_set["correction_id"]
    assert world.ok(world.get(f"/api/nonconformances/{other_ncr['ncr_id']}", who="second"))["corrections"][-1]["new_value"] == waiver

    # NCR evidence upload route and list route.
    ev2 = world.upload_evidence(f"/api/nonconformances/{ncr_id}", "contractor",
                                content=b"repair record", filename="repair.txt", description="repair record",
                                media_type="text/plain")
    assert any(e["evidence_id"] == ev2["evidence_id"]
               for e in world.ok(world.get(f"/api/nonconformances/{ncr_id}", who="contractor"))["evidence"])
    listed = world.ok(world.get("/api/nonconformances", who="contractor"))
    assert any(r["ncr_id"] == ncr_id for r in listed["records"])
    assert listed["count"] == len(listed["records"])


def test_diaries_fixed_headings_delays_confirmations_close_corrections_and_timezone(world):
    p2 = world.project2_id
    today = _local_today("Europe/London")
    site = f"Harbour Site {uuid.uuid4().hex[:6]}"
    missing = world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": site, "diary_date": today.isoformat(), "weather": "dry",
        "labour_and_plant": "6 workers"})
    assert missing.status_code == 422 and missing.json()["field"] == "activities"
    bad_delay = world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": site, "diary_date": today.isoformat(), "weather": "dry",
        "labour_and_plant": "6 workers", "activities": "wall pour",
        "delays": [{"description": "Late truck"}]})
    assert bad_delay.status_code == 422 and bad_delay.json()["field"] == "delays"
    future = world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": site, "diary_date": (today + timedelta(days=1)).isoformat(),
        "weather": "dry", "labour_and_plant": "6 workers", "activities": "wall pour"})
    assert future.status_code == 422 and future.json()["field"] == "diary_date"

    created = world.ok(world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": site, "diary_date": today.isoformat(), "weather": "dry, 12 degC",
        "labour_and_plant": "6 operatives and one pump", "activities": "Wall pour",
        "instructions": "RFI 22 answered", "visitors": "Client rep visited",
        "delays": [{"description": "Second truck 40 minutes late", "reported_by": "Foreman J. Smith"}],
        "incidents": "none", "things_to_confirm": ["curing start time", "cube sampling witness"]}))
    diary_id = created["diary_id"]
    assert created["status"] == "open"
    assert created["headings"] == ["weather", "labour_and_plant", "activities", "deliveries",
                                   "instructions", "visitors", "delays", "incidents"]
    assert created["delays"] == [{"description": "Second truck 40 minutes late", "reported_by": "Foreman J. Smith"}]
    assert created["open_confirmations"] == ["curing start time", "cube sampling witness"]

    duplicate = world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": site, "diary_date": today.isoformat(), "weather": "dry",
        "labour_and_plant": "6 workers", "activities": "again"})
    assert duplicate.status_code == 409
    assert "site_name" in duplicate.json()["detail"] and "diary_date" in duplicate.json()["detail"]

    listing = world.ok(world.get("/api/diaries", who="contractor"))
    assert any(d["diary_id"] == diary_id for d in listing["diaries"])
    read = world.ok(world.get(f"/api/diaries/{diary_id}", who="contractor"))
    assert read["weather"] == "dry, 12 degC"
    # headings with nothing given are marked UNKNOWN, never filled in
    assert read["deliveries"] == "UNKNOWN"
    assert len(read["confirmations"]) == 2 and all(c["open"] is True for c in read["confirmations"])
    assert "over_temperature_holds" in read

    bad_item = world.post(f"/api/diaries/{diary_id}/confirmations", who="contractor",
                          json={"item": "not listed", "answer": "yes", "answered_on": today.isoformat()})
    assert bad_item.status_code == 422 and bad_item.json()["field"] == "item"
    future_answer = world.post(f"/api/diaries/{diary_id}/confirmations", who="contractor",
                               json={"item": "curing start time", "answer": "08:00",
                                     "answered_on": (today + timedelta(days=1)).isoformat()})
    assert future_answer.status_code == 422 and future_answer.json()["field"] == "answered_on"
    answered = world.ok(world.post(f"/api/diaries/{diary_id}/confirmations", who="contractor",
                                   json={"item": "curing start time", "answer": "Started at 08:00",
                                         "answered_on": today.isoformat()}))
    assert answered["open_confirmations"] == ["cube sampling witness"]
    again = world.post(f"/api/diaries/{diary_id}/confirmations", who="contractor",
                       json={"item": "curing start time", "answer": "changed", "answered_on": today.isoformat()})
    assert again.status_code == 409  # the original answer stays visible

    # Corrections keep old values and history, at the open stage and after close.
    fixed = world.ok(world.post(f"/api/diaries/{diary_id}/corrections", who="contractor",
                                json={"field_name": "weather", "corrected_value": "light rain, 11 degC",
                                      "reason": "rain began during pour"}))
    assert fixed["previous_value"] == "dry, 12 degC" and fixed["new_value"] == "light rain, 11 degC"
    bad_field = world.post(f"/api/diaries/{diary_id}/corrections", who="contractor",
                           json={"field_name": "nope", "corrected_value": "x", "reason": "x"})
    assert bad_field.status_code == 422 and bad_field.json()["field"] == "field_name"
    no_reason = world.post(f"/api/diaries/{diary_id}/corrections", who="contractor",
                           json={"field_name": "weather", "corrected_value": "sunny"})
    assert no_reason.status_code == 422 and no_reason.json()["field"] == "reason"

    # The day is closed with its list of things to confirm still open; nothing is deleted.
    no_note = world.post(f"/api/diaries/{diary_id}/close", who="contractor", json={})
    assert no_note.status_code == 422 and no_note.json()["field"] == "note"
    closed = world.ok(world.post(f"/api/diaries/{diary_id}/close", who="contractor",
                                 json={"note": "diary checked and closed"}))
    assert closed["status"] == "closed" and closed["open_confirmations"] == ["cube sampling witness"]
    read_closed = world.ok(world.get(f"/api/diaries/{diary_id}", who="contractor"))
    assert read_closed["status"] == "closed"
    items = {c["item"]: c for c in read_closed["confirmations"]}
    assert items["curing start time"]["open"] is False and items["curing start time"]["answer"] == "Started at 08:00"
    assert items["cube sampling witness"]["open"] is True
    assert len(read_closed["confirmations"]) == 2
    # Correction after close still allowed, keeping the old value
    late_fix = world.ok(world.post(f"/api/diaries/{diary_id}/corrections", who="contractor",
                                   json={"field_name": "visitors", "corrected_value": "Client rep and QA manager",
                                         "reason": "visitor signature list checked"}))
    assert late_fix["previous_value"] == "Client rep visited"
    assert world.ok(world.get(f"/api/diaries/{diary_id}", who="contractor"))["visitors"] == "Client rep and QA manager"

    # A second diary for another day/another site works; changing one date onto the other is refused.
    other_site = f"Other Site {uuid.uuid4().hex[:6]}"
    diary2 = world.ok(world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": other_site, "diary_date": today.isoformat(), "weather": "fine",
        "labour_and_plant": "2 workers", "activities": "inspection"}))
    clash = world.post(f"/api/diaries/{diary2['diary_id']}/corrections", who="contractor",
                       json={"field_name": "site_name", "corrected_value": site,
                             "reason": "wrong site picked"})
    assert clash.status_code == 409
    ev = world.upload_evidence(f"/api/diaries/{diary_id}", "contractor", content=b"diary scan bytes",
                               filename="diary-scan.txt", description="signed diary scan", media_type="text/plain")
    read_ev = world.ok(world.get(f"/api/diaries/{diary_id}", who="contractor"))
    assert any(e["evidence_id"] == ev["evidence_id"] for e in read_ev["evidence"])

    # Time-zone rule: a date that is today in UTC but tomorrow where the project's users are is refused,
    # and a date that is still today there is accepted.
    tz = "Pacific/Midway"  # UTC-11
    local_today = _local_today(tz)
    utc_today = datetime.now(timezone.utc).date()
    # Only assert when the two dates differ (during the UTC midnight window); otherwise check the clock source.
    from app import clock
    assert clock.today(tz).isoformat() == local_today.isoformat()
    assert clock.today("UTC").isoformat() == utc_today.isoformat()
    p_mid = world.ok(world.post("/api/projects", who="admin",
                                json={"name": f"Midway {uuid.uuid4().hex[:5]}", "site_name": "Midway Site",
                                      "timezone": tz}))
    if utc_today > local_today:
        ref = world.plan_pour(p_mid["project_id"], who="admin")
        refused = world.post(f"/api/pours/{ref['pour_id']}/inspection-requests", who="admin", json={})
        # Use diary creation for the day-dependent refusal in the project's own zone.
        refused_diary = world.post("/api/diaries", who="admin", json={
            "project_id": p_mid["project_id"], "site_name": "Midway Site", "diary_date": utc_today.isoformat(),
            "weather": "fine", "labour_and_plant": "1", "activities": "x"})
        assert refused_diary.status_code == 422 and refused_diary.json()["field"] == "diary_date"
        ok_diary = world.ok(world.post("/api/diaries", who="admin", json={
            "project_id": p_mid["project_id"], "site_name": "Midway Site", "diary_date": local_today.isoformat(),
            "weather": "fine", "labour_and_plant": "1", "activities": "x"}))
        assert ok_diary["diary_date"] == local_today.isoformat()


def test_evidence_upload_replace_download_metadata_and_encryption_at_rest(world):
    p2 = world.project2_id
    pour = world.plan_pour(p2, who="contractor")
    unique = f"SECRET-PHOTO-BYTES-{uuid.uuid4().hex}".encode()
    expired_date = (_local_today("Europe/London") - timedelta(days=2)).isoformat()
    uploaded = world.upload_evidence(f"/api/pours/{pour['pour_id']}", "contractor", content=unique,
                                     filename="cover-photo.jpg", description="cover photo before pour",
                                     expires_on=expired_date)
    assert uploaded["sha256"] == hashlib.sha256(unique).hexdigest()
    assert uploaded["size_bytes"] == len(unique)
    assert uploaded["original_filename"] == "cover-photo.jpg"
    assert uploaded["record_type"] == "pour" and uploaded["record_id"] == pour["pour_id"]
    evidence_id = uploaded["evidence_id"]

    meta = world.ok(world.get(f"/api/evidence/{evidence_id}", who="engineer"))
    assert meta["uploaded_by_name"] == "Cora Contractor"
    assert meta["expires_on"] == expired_date and meta["is_expired"] is True
    assert meta["used_before_count"] == 0 and meta["is_current"] is True
    assert meta["uploaded_at"] and meta["sha256"] == uploaded["sha256"]

    original = world.get(f"/api/evidence/{evidence_id}/file", who="engineer")
    assert original.status_code == 200 and original.content == unique
    assert original.headers.get("x-evidence-sha256") == uploaded["sha256"]

    # Bytes are encrypted at rest: plaintext never appears in any file under DATA_DIR.
    data_dir = os.environ["DATA_DIR"]
    found_plaintext = False
    for root, _dirs, files in os.walk(data_dir):
        for filename in files:
            path = os.path.join(root, filename)
            try:
                with open(path, "rb") as handle:
                    if unique in handle.read():
                        found_plaintext = True
                        break
            except OSError:
                continue
        if found_plaintext:
            break
    assert found_plaintext is False, "evidence original was stored unencrypted under DATA_DIR"

    # Replacement is a new immutable file with a reason; the old original is kept and viewable.
    replacement_bytes = f"SECOND-PHOTO-BYTES-{uuid.uuid4().hex}".encode()
    missing_reason = world.post(f"/api/evidence/{evidence_id}/replace", who="contractor",
                                files={"file": ("new.jpg", replacement_bytes, "image/jpeg")}, data={})
    assert missing_reason.status_code == 422 and missing_reason.json()["field"] == "reason"
    replaced = world.ok(world.post(f"/api/evidence/{evidence_id}/replace", who="contractor",
                                   files={"file": ("cover-photo-v2.jpg", replacement_bytes, "image/jpeg")},
                                   data={"reason": "clearer photograph of the same cover"}))
    assert replaced["previous_evidence_id"] == evidence_id
    assert replaced["sha256"] == hashlib.sha256(replacement_bytes).hexdigest()
    old_meta = world.ok(world.get(f"/api/evidence/{evidence_id}", who="engineer"))
    assert old_meta["is_current"] is False
    new_meta = world.ok(world.get(f"/api/evidence/{replaced['new_evidence_id']}", who="engineer"))
    assert new_meta["is_current"] is True and new_meta["previous_evidence_id"] == evidence_id
    assert world.get(f"/api/evidence/{evidence_id}/file", who="engineer").content == unique
    assert world.get(f"/api/evidence/{replaced['new_evidence_id']}/file", who="engineer").content == replacement_bytes
    replace_again = world.post(f"/api/evidence/{evidence_id}/replace", who="contractor",
                               files={"file": ("old.jpg", b"x", "image/jpeg")}, data={"reason": "again"})
    assert replace_again.status_code == 409
    # Upload refusals name the field
    empty = world.post(f"/api/pours/{pour['pour_id']}/evidence", who="contractor",
                       files={"file": ("empty.jpg", b"", "image/jpeg")}, data={"description": "empty"})
    assert empty.status_code == 422 and empty.json()["field"] == "file"
    no_desc = world.post(f"/api/pours/{pour['pour_id']}/evidence", who="contractor",
                         files={"file": ("a.jpg", b"abc", "image/jpeg")}, data={})
    assert no_desc.status_code == 422 and no_desc.json()["field"] == "description"

    # Evidence on an inspection request, non-conformance and diary is listed on the same record.
    ir = world.create_ir(pour["pour_id"], who="contractor")
    ev_ir = world.upload_evidence(f"/api/inspection-requests/{ir['ir_id']}", "contractor",
                                  content=b"checklist", filename="checklist.txt", description="checklist",
                                  media_type="text/plain")
    assert any(e["evidence_id"] == ev_ir["evidence_id"]
               for e in world.ok(world.get(f"/api/inspection-requests/{ir['ir_id']}", who="contractor"))["evidence"])
    ncr = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour["pour_id"], "location": "L1", "requirement_quoted": "r",
        "observation_date": _local_today().isoformat(), "observation_text": "o",
        "defect_type": "Void", "work_type": "Wall", "supplier_name": "S"}))
    ev_ncr = world.upload_evidence(f"/api/nonconformances/{ncr['ncr_id']}", "contractor",
                                   content=b"void photo", filename="void.txt", description="void photo",
                                   media_type="text/plain")
    assert any(e["evidence_id"] == ev_ncr["evidence_id"]
               for e in world.ok(world.get(f"/api/nonconformances/{ncr['ncr_id']}", who="contractor"))["evidence"])
    diary = world.ok(world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": f"Evidence Site {uuid.uuid4().hex[:5]}",
        "diary_date": _local_today().isoformat(), "weather": "fine", "labour_and_plant": "1", "activities": "pour"}))
    ev_diary = world.upload_evidence(f"/api/diaries/{diary['diary_id']}", "contractor",
                                     content=b"diary scan", filename="diary.txt", description="diary scan",
                                     media_type="text/plain")
    assert any(e["evidence_id"] == ev_diary["evidence_id"]
               for e in world.ok(world.get(f"/api/diaries/{diary['diary_id']}", who="contractor"))["evidence"])


def test_document_library_upload_search_download_blank_pdf_and_no_model_assistant(world):
    p2 = world.project2_id
    docs = world.ok(world.get(f"/api/projects/{p2}/documents", who="contractor"))
    authority = [d for d in docs["documents"] if d.get("is_authority_file")]
    assert len(authority) >= 3

    # Upload plain text; no AI model involved.
    content = (b"Site Specification Addendum 4.\n"
               b"Cold joint limit is 300 millimetres and hold point cover is 45 mm.\n"
               b"Concrete temperature at delivery must not exceed 30 degC.\n")
    bad_type = world.post(f"/api/projects/{p2}/documents", who="contractor",
                          files={"file": ("spec.txt", content, "text/plain")},
                          data={"title": "Spec", "document_type": "memo"})
    assert bad_type.status_code == 422 and bad_type.json()["field"] == "document_type"
    no_title = world.post(f"/api/projects/{p2}/documents", who="contractor",
                          files={"file": ("spec.txt", content, "text/plain")},
                          data={"document_type": "specification"})
    assert no_title.status_code == 422 and no_title.json()["field"] == "title"
    empty = world.post(f"/api/projects/{p2}/documents", who="contractor",
                       files={"file": ("empty.txt", b"", "text/plain")},
                       data={"title": "Empty", "document_type": "other"})
    assert empty.status_code == 422 and empty.json()["field"] == "file"

    uploaded = world.ok(world.post(f"/api/projects/{p2}/documents", who="contractor",
                                   files={"file": ("addendum.txt", content, "text/plain")},
                                   data={"title": "Site Specification Addendum", "document_type": "specification"}))
    doc_id = uploaded["document_id"]
    assert uploaded["title"] == "Site Specification Addendum"
    assert uploaded["document_type"] == "specification"
    assert uploaded["page_count"] >= 1 and uploaded["indexed_passages"] >= 1
    assert uploaded["sha256"] == hashlib.sha256(content).hexdigest()

    listing = world.ok(world.get(f"/api/projects/{p2}/documents", who="contractor"))
    assert any(d["document_id"] == doc_id for d in listing["documents"])
    detail = world.ok(world.get(f"/api/documents/{doc_id}", who="contractor"))
    assert detail["title"] == "Site Specification Addendum" and detail["uploaded_at"]
    original = world.get(f"/api/documents/{doc_id}/file", who="contractor")
    assert original.status_code == 200 and original.content == content

    # Search works with no AI model connected and gives document, page and section citations.
    search = world.ok(world.get(f"/api/projects/{p2}/documents/search", who="contractor",
                                params={"q": "cold joint limit"}))
    assert search["count"] >= 1
    hit = [r for r in search["results"] if r["document_id"] == doc_id][0]
    assert "300 millimetres" in hit["text"]
    assert hit["citation"] and hit["page"] >= 1 and "title" in hit
    # Citation can be opened at the cited page: the passage carries an anchor URL, and the file
    # route answers inline with the page/section headers for citation opening.
    assert "#page=" in hit["open_url"] and f"page={hit['page']}" in hit["open_url"]
    opened = world.get(f"/api/documents/{doc_id}/file?inline=1&page={hit['page']}&section={hit.get('section') or ''}",
                       who="contractor")
    assert opened.status_code == 200 and opened.content == content
    assert opened.headers.get("x-citation-page") == str(hit["page"])
    missing_q = world.get(f"/api/projects/{p2}/documents/search", who="contractor")
    assert missing_q.status_code == 422
    authority_search = world.ok(world.get(f"/api/projects/{p2}/documents/search", who="contractor",
                                          params={"q": "mass concrete core temperature"}))
    assert authority_search["count"] >= 1
    auth_hits = authority_search["results"]
    assert all("#page=" in h["open_url"] for h in auth_hits)
    # Assistant sources are enriched with their product document, page and a citation open URL.
    from app import ai as ai_module
    teaching = [d for d in docs["documents"] if d.get("authority_name") == "1_TEACHING_CONCRETE_POURS.md"][0]
    enriched = ai_module._enrich_sources(world.customer_id, p2, [{
        "kind": "file", "pointer": f"{teaching['document_id']}@abcdef12:p:0-80#1",
        "path": "1_TEACHING_CONCRETE_POURS.md", "version": "abcdef12"}])
    assert enriched[0]["document_id"] == teaching["document_id"]
    assert enriched[0]["citation"].startswith("document:1_TEACHING_CONCRETE_POURS.md")
    assert "#page=" in enriched[0]["open_url"] and "inline=1" in enriched[0]["open_url"]

    # A blank PDF page is kept and its page without text is named, never filled in.
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    blank_buffer = io.BytesIO()
    writer.write(blank_buffer)
    blank_bytes = blank_buffer.getvalue()
    blank = world.ok(world.post(f"/api/projects/{p2}/documents", who="contractor",
                                files={"file": ("scan.pdf", blank_bytes, "application/pdf")},
                                data={"title": "Blank scan", "document_type": "other"}))
    assert blank["page_count"] >= 1
    assert 1 in blank["pages_without_text"]
    assert world.get(f"/api/documents/{blank['document_id']}/file", who="contractor").content == blank_bytes

    # A cut PDF is read as far as it goes, its cut text is named and leaves a searchable
    # "cut text" marker instead of vanishing into zero passages.
    import fitz
    cut_doc = fitz.open()
    page_obj = cut_doc.new_page()
    page_obj.insert_text((72, 72), "Cut specification page: cover 40 mm and striking 12 hours.")
    full_pdf = cut_doc.tobytes()
    cut_doc.close()
    cut_bytes = full_pdf[: max(1, len(full_pdf) - 40)]  # removes the %%EOF mark
    assert b"%%EOF" not in cut_bytes[-2048:]
    cut_upload = world.ok(world.post(f"/api/projects/{p2}/documents", who="contractor",
                                     files={"file": ("cut-spec.pdf", cut_bytes, "application/pdf")},
                                     data={"title": "Cut specification", "document_type": "specification"}))
    assert cut_upload["text_incomplete"] is True and cut_upload["incomplete"]
    cut_detail = world.ok(world.get(f"/api/documents/{cut_upload['document_id']}", who="contractor"))
    assert cut_detail["text_incomplete"] is True and "cut" in cut_detail["incomplete"].lower()
    cut_search = world.ok(world.get(f"/api/projects/{p2}/documents/search", who="contractor",
                                    params={"q": "CUT TEXT"}))
    markers = [r for r in cut_search["results"] if r["document_id"] == cut_upload["document_id"]]
    assert markers and "cut text" in markers[0]["text"].lower()

    # Assistant with no AI model connected: question route still answers a signed-in person and says so.
    question = world.post(f"/api/projects/{p2}/assistant/questions", who="contractor",
                          json={"question": "What is the hold point cover on this project?"})
    assert question.status_code == 200
    answer = question.json()
    assert answer["ai_connected"] is False
    assert answer["status"] == "unavailable"
    assert "No AI model is connected" in answer["answer"]
    assert answer["reason"] and answer["turn_id"]
    assert answer["sources"] == [] and answer["removed"] == []
    missing_question = world.post(f"/api/projects/{p2}/assistant/questions", who="contractor", json={})
    assert missing_question.status_code == 422 and missing_question.json()["field"] == "question"

    key = f"q-{uuid.uuid4().hex}"
    first = world.ok(world.post(f"/api/projects/{p2}/assistant/questions", who="contractor",
                                json={"question": "What does File 1 say about curing?", "idempotency_key": key}))
    repeat = world.ok(world.post(f"/api/projects/{p2}/assistant/questions", who="contractor",
                                 json={"question": "What does File 1 say about curing?", "idempotency_key": key}))
    assert repeat["turn_id"] == first["turn_id"]
    turns = world.ok(world.get(f"/api/projects/{p2}/assistant/turns", who="contractor", params={"limit": 50}))
    assert any(t["turn_id"] == first["turn_id"] for t in turns["turns"])
    assert turns["count"] == len(turns["turns"])

    assert world.get("/api/admin/ai/status", who="contractor").status_code == 403
    status = world.ok(world.get("/api/admin/ai/status", who="admin"))
    assert status["ai_connected"] is False
    assert "no ai model" in status["status"].lower()
    assert status["provider"] is None and status["model"] is None
    probe = world.ok(world.post("/api/admin/ai/test", who="admin", json={"probe": "hello"}))
    assert probe["connected"] is False and probe["status"] == "unavailable" and probe["message"]
    missing_probe = world.post("/api/admin/ai/test", who="admin", json={})
    assert missing_probe.status_code == 422 and missing_probe.json()["field"] == "probe"


def test_notifications_notify_held_people_read_send_open_and_escalations(world):
    p2 = world.project2_id
    contractor_id = world.users["contractor"]["user_id"]
    second_id = world.users["second"]["user_id"]

    assert world.post("/api/notifications/notify", who="contractor", json={
        "recipient_user_id": contractor_id, "kind": "system", "subject": "Hi", "message": "Hi"}).status_code == 403
    bad_kind = world.post("/api/notifications/notify", who="admin", json={
        "recipient_user_id": contractor_id, "kind": "promo", "subject": "Hi", "message": "Hi"})
    assert bad_kind.status_code == 422 and bad_kind.json()["field"] == "kind"
    free_address = world.post("/api/notifications/notify", who="admin", json={
        "recipient_user_id": "made-up-person", "kind": "system", "subject": "Hi", "message": "Hi"})
    assert free_address.status_code == 404
    other_customer = world.post("/api/notifications/notify", who="admin", json={
        "recipient_user_id": second_id, "kind": "system", "subject": "Hi", "message": "Hi"})
    assert other_customer.status_code == 404
    missing = world.post("/api/notifications/notify", who="admin",
                         json={"recipient_user_id": contractor_id, "kind": "system", "subject": "Hi"})
    assert missing.status_code == 422 and missing.json()["field"] == "message"

    subject = f"Site notice {uuid.uuid4().hex[:8]}"
    queued = world.ok(world.post("/api/notifications/notify", who="admin", json={
        "recipient_user_id": contractor_id, "kind": "system", "subject": subject,
        "message": "Remember the pour permit is in the site office."}))
    assert queued["status"] in ("stored", "pending") and queued["delivery_state"] in ("outbox", "pending")
    assert queued["notice_id"] and queued["created_at"]

    inbox = world.ok(world.get("/api/notifications", who="contractor"))
    assert inbox["unread_count"] >= 1
    notice = [n for n in inbox["notices"] if n["notice_id"] == queued["notice_id"]][0]
    assert notice["subject"] == subject and notice["read"] is False
    # Another person cannot read somebody else's notice.
    assert world.post(f"/api/notifications/{queued['notice_id']}/read", who="engineer").status_code == 404
    marked = world.ok(world.post(f"/api/notifications/{queued['notice_id']}/read", who="contractor"))
    assert marked["read"] is True
    inbox2 = world.ok(world.get("/api/notifications", who="contractor"))
    assert [n for n in inbox2["notices"] if n["notice_id"] == queued["notice_id"]][0]["read"] is True

    # No provider is configured in the suite: the notice stays stored in the outbox, nothing is lost or faked.
    sent = world.ok(world.post("/api/notifications/send-open", who="admin"))
    assert set(sent) >= {"attempted_count", "sent_count", "failed_count", "unsure_count", "checked_at"}
    assert sent["sent_count"] == 0 and sent["failed_count"] == 0

    # Escalation scan: an NCR raised more than 24 h after the observation is flagged and notices raised once.
    old_day = (_local_today() - timedelta(days=3)).isoformat()
    late = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": world.plan_pour(p2, who="contractor")["pour_id"], "location": "L3",
        "requirement_quoted": "r", "observation_date": old_day,
        "observation_text": "late raised observation", "defect_type": "Cold joint",
        "work_type": f"Late scan {uuid.uuid4().hex[:5]}", "supplier_name": "Supplier late"}))
    key = f"esc-{uuid.uuid4().hex}"
    run1 = world.ok(world.post("/api/escalations/run", who="admin", json={"idempotency_key": key}))
    assert run1["flagged_ncrs"] >= 1 and run1["notices_created"] >= 1
    assert run1["checked_at"]
    repeat = world.ok(world.post("/api/escalations/run", who="admin", json={"idempotency_key": key}))
    assert repeat == run1
    run2 = world.ok(world.post("/api/escalations/run", who="admin", json={}))
    assert run2["flagged_ncrs"] == 0 and run2["notices_created"] == 0
    eng_inbox = world.ok(world.get("/api/notifications", who="engineer"))
    assert any("late" in (n.get("subject") or "").lower() or "24" in (n.get("message") or "")
               for n in eng_inbox["notices"])
    assert late["ncr_id"]


def test_registers_dashboard_and_audit_verify(world):
    p2 = world.project2_id
    today = _local_today()
    now = datetime.now(timezone.utc)

    # Data for the registers.
    fresh = world.plan_pour(p2, who="contractor")
    ir = world.create_ir(fresh["pour_id"], who="contractor")
    started = world.started_pour(p2, contractor="contractor", engineer="engineer")
    world.ok(world.post(f"/api/pours/{started['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": (today - timedelta(days=28)).isoformat(), "specimens": [
            {"failure_load_kn": 560}, {"failure_load_kn": 548}]}]}))
    # striking due: H = 12, finished 24 h ago
    due = world.started_pour(p2, contractor="contractor", engineer="engineer")
    world.ok(world.post(f"/api/pours/{due['pour_id']}/formwork-striking", who="contractor", json={
        "proposed_hours": 12, "strength_source": "none", "designer_required_nmm2": 5}))
    world.ok(world.post(f"/api/pours/{due['pour_id']}/finish", who="contractor", json={
        "finished_at": (now - timedelta(hours=24)).isoformat(), "volume_poured_m3": 16.2,
        "deviation_reason": "minor"}))
    # volume deviation (major) and strength not accepted
    dev = world.started_pour(p2, contractor="contractor", engineer="engineer")
    world.ok(world.post(f"/api/pours/{dev['pour_id']}/finish", who="contractor",
                        json={"finished_at": now.isoformat(), "volume_poured_m3": 15.0}))
    bad = world.started_pour(p2, contractor="contractor", engineer="engineer")
    world.ok(world.post(f"/api/pours/{bad['pour_id']}/cylinder-tests", who="contractor", json={
        "grade": "C30/37", "specimen_type": "cylinder",
        "samples": [{"age_days": 28, "sampling_date": (today - timedelta(days=28)).isoformat(), "specimens": [
            {"failure_load_kn": _strength_load(26.0)}, {"failure_load_kn": _strength_load(26.0)}]}]}))
    refused_acc = world.ok(world.post(f"/api/pours/{bad['pour_id']}/strength-acceptance", who="engineer", json={}))
    assert refused_acc["status"] == "not accepted"
    open_ncr = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": fresh["pour_id"], "location": "Register Lane", "requirement_quoted": "r",
        "observation_date": today.isoformat(), "observation_text": "register test",
        "defect_type": "Void", "work_type": f"Register {uuid.uuid4().hex[:5]}", "supplier_name": "Reg Supplier"}))

    for name in ("pours_awaiting_inspection", "inspection_requests_by_age", "tests_due_28d", "striking_due",
                 "open_nonconformances", "strength_not_accepted", "volume_deviations", "recurring_defects"):
        got = world.ok(world.get("/api/registers", who="admin",
                                 params={"register": name, "project_id": p2, "limit": 1000}))
        assert got["register"] == name and isinstance(got["rows"], list) and isinstance(got["totals"], dict)
        assert got["count"] == len(got["rows"]) and got["generated_at"]

    awaiting = world.ok(world.get("/api/registers", who="admin",
                                  params={"register": "pours_awaiting_inspection", "project_id": p2, "limit": 1000}))
    assert any(r["pour_id"] == fresh["pour_id"] for r in awaiting["rows"])
    by_age = world.ok(world.get("/api/registers", who="admin",
                                params={"register": "inspection_requests_by_age", "project_id": p2, "limit": 1000}))
    assert any(r["ir_id"] == ir["ir_id"] and "age_hours" in r for r in by_age["rows"])
    tests_due = world.ok(world.get("/api/registers", who="admin",
                                   params={"register": "tests_due_28d", "project_id": p2, "limit": 1000}))
    assert any(r["pour_id"] == started["pour_id"] for r in tests_due["rows"])
    striking = world.ok(world.get("/api/registers", who="admin",
                                  params={"register": "striking_due", "project_id": p2, "limit": 1000}))
    assert any(r["pour_id"] == due["pour_id"] for r in striking["rows"])
    open_reg = world.ok(world.get("/api/registers", who="admin",
                                  params={"register": "open_nonconformances", "project_id": p2, "limit": 1000}))
    assert any(r["ncr_id"] == open_ncr["ncr_id"] for r in open_reg["rows"])
    not_acc = world.ok(world.get("/api/registers", who="admin",
                                 params={"register": "strength_not_accepted", "project_id": p2, "limit": 1000}))
    assert any(r["pour_id"] == bad["pour_id"] for r in not_acc["rows"])
    deviations = world.ok(world.get("/api/registers", who="admin",
                                    params={"register": "volume_deviations", "project_id": p2, "limit": 1000}))
    assert any(r["pour_id"] == dev["pour_id"] for r in deviations["rows"])
    invalid = world.get("/api/registers", who="admin", params={"register": "nope"})
    assert invalid.status_code == 422 and invalid.json()["field"] == "register"
    missing = world.get("/api/registers", who="admin")
    assert missing.status_code == 422

    # Dashboard layout is per user; the user is always the token's.
    user_id = world.users["admin"]["user_id"]
    dash = world.ok(world.get("/api/dashboard", who="admin"))
    assert dash["user_id"] == user_id
    assert dash["layout"]["widget_ids"] and dash["layout"]["columns"] >= 1
    assert isinstance(dash["summary"], dict)
    saved = world.ok(world.put("/api/dashboard/layout", who="admin",
                               json={"widget_ids": ["pours_awaiting_inspection", "open_nonconformances"],
                                     "columns": 2, "user_id": "someone-else"}))
    assert saved["updated_by"] == user_id
    assert saved["layout"]["columns"] == 2
    assert saved["layout"]["widget_ids"] == ["pours_awaiting_inspection", "open_nonconformances"]
    dash2 = world.ok(world.get("/api/dashboard", who="admin"))
    assert dash2["layout"]["widget_ids"] == ["pours_awaiting_inspection", "open_nonconformances"]
    assert dash2["layout"]["columns"] == 2
    other_dash = world.ok(world.get("/api/dashboard", who="engineer"))
    assert other_dash["user_id"] == world.users["engineer"]["user_id"]
    bad_cols = world.put("/api/dashboard/layout", who="admin",
                         json={"widget_ids": ["x"], "columns": 0})
    assert bad_cols.status_code == 422 and bad_cols.json()["field"] == "columns"
    bad_widgets = world.put("/api/dashboard/layout", who="admin",
                            json={"widget_ids": "not-a-list", "columns": 2})
    assert bad_widgets.status_code == 422 and bad_widgets.json()["field"] == "widget_ids"

    # Audit query and chain verification for the customer.
    audit = world.ok(world.get("/api/audit", who="admin", params={"verify": "true", "limit": 200}))
    assert audit["verified"] is True and audit["violations"] == []
    assert isinstance(audit["events"], list) and audit["count"] == len(audit["events"])
    assert audit["total"] >= audit["count"]
    assert audit["last"]["number"] and audit["last"]["hash"]
    assert all(e.get("number") for e in audit["events"])
    assert all(e.get("when") or e.get("created_at") or e.get("at") for e in audit["events"])
    limited = world.ok(world.get("/api/audit", who="admin", params={"limit": 2}))
    assert limited["count"] <= 2
    future_since = (now + timedelta(days=2)).isoformat()
    none_since = world.ok(world.get("/api/audit", who="admin", params={"since": future_since}))
    assert none_since["count"] == 0


def test_temperature_exceedance_hold_decision_authority_and_diary_beside(world):
    p2 = world.project2_id
    # Name the role the project's documents authorise for an exceedance.
    world.ok(world.post(f"/api/projects/{p2}/exceedance-authority", who="admin",
                        json={"authorised_role": "client_representative",
                              "source_document": "Project Specification Section 16.2.4"}))
    run = world.started_pour(p2, contractor="contractor", engineer="engineer", mass_concrete=True)
    pour_id = run["pour_id"]

    missing_source = world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="contractor", json={
        "arrival_temperature_c": 35, "limit_temperature_c": 30})
    assert missing_source.status_code == 422 and missing_source.json()["field"] == "limit_source"
    not_over = world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="contractor", json={
        "arrival_temperature_c": 30, "limit_temperature_c": 30, "limit_source": "Spec 16.2"})
    assert not_over.status_code == 422 and not_over.json()["field"] == "arrival_temperature_c"

    exceedance = world.ok(world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="contractor", json={
        "arrival_temperature_c": 35, "limit_temperature_c": 30,
        "limit_source": "Project Specification Section 16.2.1"}))
    assert exceedance["requires_decision"] is True
    assert exceedance["authorised_role"] == "client_representative"
    assert exceedance["authority_source"] == "Project Specification Section 16.2.4"
    assert exceedance["concrete_discharged_as_accepted"] is False
    exc_id = exceedance["exceedance_id"]

    held = world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))
    assert held["hold_reason"] == "over-temperature arrival hold"
    hold_view = [h for h in held["temperature_holds"] if h["exceedance_id"] == exc_id][0]
    assert hold_view["status"] == "hold" and hold_view["concrete_discharged_as_accepted"] is False
    assert hold_view["arrival_temperature_c"] == 35 and hold_view["limit_temperature_c"] == 30

    # A diary read beside it shows the over-temperature holds for its project.
    diary = world.ok(world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": f"Hold Site {uuid.uuid4().hex[:5]}",
        "diary_date": _local_today().isoformat(), "weather": "hot",
        "labour_and_plant": "4", "activities": "mass pour"}))
    diary_read = world.ok(world.get(f"/api/diaries/{diary['diary_id']}", who="contractor"))
    assert any(h["exceedance_id"] == exc_id for h in diary_read["over_temperature_holds"])

    # Decision rules: fixed set, role held, role named by the project, and sole-practitioner.
    bad_decision = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="client", json={
        "decision": "MAYBE", "decider_role": "client_representative", "reason": "x", "reference": "R"})
    assert bad_decision.status_code == 422 and bad_decision.json()["field"] == "decision"
    bad_role_field = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "site_manager", "reason": "x", "reference": "R"})
    assert bad_role_field.status_code == 422 and bad_role_field.json()["field"] == "decider_role"
    missing_reason = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "client_representative", "reference": "R"})
    assert missing_reason.status_code == 422 and missing_reason.json()["field"] == "reason"
    wrong_person = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="engineer", json={
        "decision": "RELEASE", "decider_role": "client_representative", "reason": "x", "reference": "R"})
    assert wrong_person.status_code == 403
    wrong_named_role = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="engineer", json={
        "decision": "RELEASE", "decider_role": "supervising_engineer", "reason": "x", "reference": "R"})
    assert wrong_named_role.status_code == 403
    assert "client_representative" in wrong_named_role.json()["detail"]

    released = world.ok(world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "client_representative",
        "reason": "Mix adjusted and slump tested; concrete may be placed", "reference": "CR-2026-014"}))
    assert released["status"] == "released"
    assert released["same_person"] is False
    assert released["decider_name"] == "Cara Client"
    assert released["authority_recorded_by_person"] is True
    again = world.post(f"/api/temperature-exceedances/{exc_id}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "client_representative", "reason": "again", "reference": "R"})
    assert again.status_code == 409
    after_release = world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))
    view_after = [h for h in after_release["temperature_holds"] if h["exceedance_id"] == exc_id][0]
    assert view_after["decision"] == "RELEASE" and view_after["reference"] == "CR-2026-014"
    assert view_after["concrete_discharged_as_accepted"] is True
    assert after_release["hold_reason"] is None

    # A refused arrival stays held for that concrete and cannot be decided twice.
    exc2 = world.ok(world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="contractor", json={
        "arrival_temperature_c": 33, "limit_temperature_c": 30, "limit_source": "Project Specification Section 16.2.1"}))
    refused = world.ok(world.post(f"/api/temperature-exceedances/{exc2['exceedance_id']}/decision", who="client", json={
        "decision": "REFUSE", "decider_role": "client_representative",
        "reason": "Too hot at delivery", "reference": "CR-2026-015"}))
    assert refused["status"] == "refused"
    after_refuse = world.ok(world.get(f"/api/pours/{pour_id}", who="contractor"))
    refused_view = [h for h in after_refuse["temperature_holds"] if h["exceedance_id"] == exc2["exceedance_id"]][0]
    assert refused_view["concrete_discharged_as_accepted"] is False and refused_view["decision"] == "REFUSE"
    assert after_refuse["hold_reason"] == "over-temperature arrival refused"
    assert world.post(f"/api/temperature-exceedances/{exc2['exceedance_id']}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "client_representative", "reason": "changed mind", "reference": "R"}).status_code == 409

    # Sole practitioner on this role: the client representative reports and decides; nobody else holds that role.
    exc3 = world.ok(world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="client", json={
        "arrival_temperature_c": 31, "limit_temperature_c": 30, "limit_source": "Project Specification Section 16.2.1"}))
    sole = world.ok(world.post(f"/api/temperature-exceedances/{exc3['exceedance_id']}/decision", who="client", json={
        "decision": "RELEASE", "decider_role": "client_representative",
        "reason": "Only holder of the role releases", "reference": "CR-2026-016"}))
    assert sole["same_person"] is True


def test_exports_all_routes_readable_whole_included_sections_and_injection_safe(world):
    p2 = world.project2_id
    today = _local_today()
    now = datetime.now(timezone.utc)

    # A rich pour whose text starts with spreadsheet formula characters.
    pour = world.ok(world.post("/api/pours", who="contractor", json=world.pour_payload(
        p2, element_name="=1+1 Wall", location="+Cmd|'/C calc'!A0", drawing_ref="-S-101",
        spec_ref="@Spec", waste_percent=5, mass_concrete=True)))
    pour_id = pour["pour_id"]
    ir = world.create_ir(pour_id, who="contractor")
    world.record_result(ir["ir_id"], "ACCEPTED", who="engineer")
    world.ok(world.post(f"/api/pours/{pour_id}/start", who="contractor",
                        json={"started_at": (now - timedelta(hours=30)).isoformat()}))
    world.add_readings(pour_id, [28, 34, 31], [12, 12, 12], who="contractor",
                       core=[68, 60, 55], surface=[45, 40, 35])
    world.ok(world.post(f"/api/pours/{pour_id}/early-strength", who="contractor", json={}))
    world.ok(world.post(f"/api/pours/{pour_id}/formwork-striking", who="contractor", json={
        "proposed_hours": 36, "strength_source": "early_strength", "designer_required_nmm2": 5}))
    world.ok(world.post(f"/api/pours/{pour_id}/finish", who="contractor", json={
        "finished_at": (now - timedelta(hours=1)).isoformat(), "volume_poured_m3": 16.2,
        "deviation_reason": "minor loss"}))
    ncr = world.ok(world.post("/api/nonconformances", who="engineer", json={
        "pour_id": pour_id, "location": "=HYPERLINK(\"http://x\")", "requirement_quoted": "sound concrete",
        "observation_date": today.isoformat(), "observation_text": "+cmd test text",
        "defect_type": "Void", "work_type": "Wall", "supplier_name": "Supplier X"}))
    world.ok(world.post(f"/api/pours/{pour_id}/temperature-exceedance", who="contractor", json={
        "arrival_temperature_c": 34, "limit_temperature_c": 30, "limit_source": "Spec 16.2"}))
    world.upload_evidence(f"/api/pours/{pour_id}", "contractor", content=b"export evidence bytes",
                          filename="pour-photo.jpg", description="photo for export")
    diary = world.ok(world.post("/api/diaries", who="contractor", json={
        "project_id": p2, "site_name": f"Export Site {uuid.uuid4().hex[:5]}",
        "diary_date": today.isoformat(), "weather": "dry", "labour_and_plant": "5",
        "activities": "=cmd diary activity"}))
    world.ok(world.post(f"/api/diaries/{diary['diary_id']}/close", who="contractor", json={"note": "closed"}))

    # Pour export in all three formats: whole and readable, with include sections and hold decisions.
    for fmt in ("docx", "xlsx", "pdf"):
        resp = world.ok(world.post(f"/api/pours/{pour_id}/export", who="admin", json={"format": fmt}))
        assert resp["format"] == fmt and resp["file_name"].endswith("." + fmt)
        raw, parsed = _parse_export(resp, fmt)
        assert set(resp["included_sections"]) >= {"overview", "reconciliation", "nonconformances",
                                                  "temperature_readings", "early_strength",
                                                  "striking_assessments", "over_temperature_holds",
                                                  "evidence", "closeout"}
        if fmt == "docx":
            text = _docx_text(parsed)
            assert "1+1 Wall" in text
            assert "GMT" in text or "BST" in text  # times shown in the project's own zone
        elif fmt == "xlsx":
            values = []
            for ws in parsed.worksheets:
                for row in ws.iter_rows(values_only=True):
                    values.extend(v for v in row if v is not None)
            assert any(isinstance(v, str) and "1+1 Wall" in v for v in values)
            assert not any(isinstance(v, str) and v.startswith(("=", "+", "@")) for v in values)
            assert any(isinstance(v, (int, float)) for v in values)
        else:
            assert len(parsed.pages) > 0

    bad_format = world.post(f"/api/pours/{pour_id}/export", who="admin", json={"format": "csv"})
    assert bad_format.status_code == 422 and bad_format.json()["field"] == "format"
    assert world.post(f"/api/pours/{pour_id}/export", who="contractor", json={"format": "csv"}).status_code == 422

    # Striking assessment export reads as a document.
    striking = world.ok(world.post(f"/api/pours/{pour_id}/exports/striking-assessment", who="admin",
                                   json={"format": "pdf"}))
    _parse_export(striking, "pdf")
    assert set(striking["included_sections"]) >= {"striking_assessments", "approval_requests",
                                                  "approvals_and_withdrawals"}

    # Inspection request, non-conformance and diary exports.
    ir_export = world.ok(world.post(f"/api/inspection-requests/{ir['ir_id']}/export", who="admin",
                                    json={"format": "docx"}))
    raw_ir, doc_ir = _parse_export(ir_export, "docx")
    assert ir["ir_number"] in _docx_text(doc_ir)
    assert set(ir_export["included_sections"]) >= {"overview", "checks", "points_and_criteria",
                                                   "result_history", "evidence"}

    ncr_export = world.ok(world.post(f"/api/nonconformances/{ncr['ncr_id']}/export", who="admin",
                                     json={"format": "xlsx"}))
    _raw, wb_ncr = _parse_export(ncr_export, "xlsx")
    assert set(ncr_export["included_sections"]) >= {"overview", "status_history", "approvals_and_dispositions",
                                                    "recurrence_risk", "corrections", "evidence"}
    ncr_values = []
    for ws in wb_ncr.worksheets:
        for row in ws.iter_rows(values_only=True):
            ncr_values.extend(v for v in row if v is not None)
    assert not any(isinstance(v, str) and v.startswith(("=", "+", "@")) for v in ncr_values)

    diary_export = world.ok(world.post(f"/api/diaries/{diary['diary_id']}/export", who="admin",
                                       json={"format": "pdf"}))
    _raw_d, pdf_diary = _parse_export(diary_export, "pdf")
    assert "over_temperature_holds" in diary_export["included_sections"]
    assert set(diary_export["included_sections"]) >= {"headings", "delays", "confirmations", "evidence"}
    assert len(pdf_diary.pages) > 0

    # Cylinder test register for the project as xlsx keeps numbers numeric and formula text neutralised.
    register_export = world.ok(world.post(f"/api/projects/{p2}/exports/cylinder-tests", who="admin",
                                          json={"format": "xlsx"}))
    _raw_r, wb_reg = _parse_export(register_export, "xlsx")
    assert wb_reg.sheetnames
    assert set(register_export["included_sections"]) >= {"cylinder_tests", "acceptance_status"}
