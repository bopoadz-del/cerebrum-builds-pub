"""Tables of the concrete-pour platform, made through the database block."""
from __future__ import annotations

from typing import Any

KEY = {"type": "text", "key": True}
T = {"type": "text"}
I = {"type": "integer"}
B = {"type": "boolean"}
J = {"type": "json"}
D = {"type": "decimal", "places": 6, "digits": 28}

# name -> (columns, unique constraints)
TABLES: dict[str, tuple[dict[str, Any], list[list[str]]]] = {
    "idempotency_keys": ({"id": KEY, "customer_id": T, "scope": T, "key": T, "response_json": T, "created_at": T}, [["customer_id", "scope", "key"]]),
    "memberships": ({"id": KEY, "customer_id": T, "user_id": T, "role": T, "blocked": B, "created_at": T}, [["customer_id", "user_id"]]),
    "projects": ({"id": KEY, "customer_id": T, "name": T, "site_name": T, "timezone": T, "spec_reference": T,
                  "authorised_exceedance_role": T, "authorised_exceedance_role_source": T,
                  "authorised_exceedance_role_set_by": T, "created_by": T, "created_at": T}, []),
    "project_roles": ({"id": KEY, "customer_id": T, "project_id": T, "user_id": T, "project_role": T,
                       "granted_by": T, "created_at": T}, [["project_id", "user_id", "project_role"]]),
    "limit_settings": ({"id": KEY, "customer_id": T, "key": T, "value": T, "source": T, "version": I,
                        "effective_from": T, "changed_by": T, "created_at": T}, [["customer_id", "key", "version"]]),
    "project_settings": ({"id": KEY, "customer_id": T, "project_id": T, "key": T, "value": T, "source": T,
                          "version": I, "effective_from": T, "changed_by": T, "created_at": T},
                         [["project_id", "key", "version"]]),
    "defect_table": ({"id": KEY, "customer_id": T, "defect_name": T, "severity": T, "action": T, "source": T,
                      "version": I, "changed_by": T, "created_at": T}, [["customer_id", "defect_name", "version"]]),
    "pours": ({"id": KEY, "customer_id": T, "project_id": T, "element_name": T, "location": T, "drawing_ref": T,
               "spec_ref": T, "concrete_grade": T, "shape": T, "length_m": T, "width_m": T, "thickness_m": T,
               "diameter_m": T, "height_m": T, "element_count": I, "waste_percent": T, "mass_concrete": B,
               "net_planned_volume_m3": T, "net_planned_volume_exact": T, "order_volume_m3": T, "status": T,
               "hold_reason": T, "started_at": T, "finished_at": T, "volume_poured_m3": T, "difference_m3": T,
               "difference_percent": T, "deviation_grade": T, "ncr_id": T, "closure_id": T, "reopened_count": I,
               "over_temperature_hold": B, "created_by": T, "created_at": T, "updated_at": T}, []),
    "formula_results": ({"id": KEY, "customer_id": T, "project_id": T, "record_type": T, "record_id": T,
                         "formula_key": T, "formula_text": T, "inputs_json": T, "result_json": T, "unit": T,
                         "display": T, "defaults_used_json": T, "overrides_used_json": T, "sources_json": T,
                         "compared_json": T, "is_acceptance_result": B, "label": T, "supersedes_result_id": T,
                         "created_by": T, "created_at": T}, []),
    "inspection_requests": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "ir_number": T,
                             "activity": T, "location": T, "drawing_ref": T, "spec_ref": T, "requested_at": T,
                             "checks_json": T, "signatory": T, "structural_hold_point": B, "points_json": T,
                             "status": T, "notice_hours": T, "required_notice_hours": T, "criteria_ready": B,
                             "pour_held": B, "current_result_id": T, "hold_released": B, "created_by": T,
                             "created_at": T, "updated_at": T}, [["customer_id", "ir_number"]]),
    "inspection_results": ({"id": KEY, "customer_id": T, "project_id": T, "ir_id": T, "result": T,
                            "condition_note": T, "reason": T, "recorded_by": T, "recorded_at": T,
                            "ncr_id": T, "hold_released": B, "previous_result_id": T, "corrects_result_id": T}, []),
    "inspection_corrections": ({"id": KEY, "customer_id": T, "ir_id": T, "field_name": T, "previous_value_json": T,
                                "new_value_json": T, "reason": T, "corrected_by": T, "corrected_at": T}, []),
    "temperature_readings": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "reading_order": I,
                              "temperature_c": T, "duration_hours": T, "core_temperature_c": T,
                              "surface_temperature_c": T, "recorded_at": T, "risk": B, "risk_reason": T,
                              "difference_c": T, "core_exceeded": B, "diff_exceeded": B,
                              "superseded_by": T, "supersedes_reading_id": T, "correction_reason": T,
                              "created_by": T, "created_at": T}, []),
    "temperature_corrections": ({"id": KEY, "customer_id": T, "reading_id": T, "pour_id": T, "field_name": T,
                                 "previous_value": T, "new_value": T, "reason": T, "corrected_by": T,
                                 "created_at": T, "restated_early_strength_result_id": T,
                                 "restated_assessments_json": T, "approval_reopened": B}, []),
    "striking_assessments": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "proposed_hours": T,
                              "project_min_hours": T, "strength_source": T, "strength_at_striking_nmm2": T,
                              "designer_required_nmm2": T, "floor_hours": T, "h_hours": T, "strength_met": B,
                              "failed_checks_json": T, "answer": T, "strength_provenance_id": T,
                              "special_approval_used": B, "approval_request_id": T, "approval_id": T,
                              "superseded_assessment_id": T, "status": T, "reopened_for_approval": B,
                              "created_by": T, "created_at": T}, []),
    "approval_requests": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "action_type": T,
                           "target_id": T, "requester_id": T, "reason": T, "expires_in_hours": T, "expires_at": T,
                           "status": T, "deciding_role": T, "reference": T, "note": T, "decided_by": T,
                           "decided_at": T, "same_person": B, "created_at": T}, []),
    "approvals": ({"id": KEY, "customer_id": T, "project_id": T, "approval_request_id": T, "pour_id": T,
                   "action_type": T, "status": T, "reference": T, "note": T, "approved_by": T, "approved_at": T,
                   "same_person": B, "withdrawn_by": T, "withdrawn_at": T, "withdraw_reason": T, "expires_at": T,
                   "reopened_for_approval": B, "created_at": T}, []),
    "temperature_exceedances": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "hold_id": T,
                                 "arrival_temperature_c": T, "limit_temperature_c": T, "limit_source": T,
                                 "status": T, "authorised_role": T, "authority_source": T, "requires_decision": B,
                                 "concrete_discharged_as_accepted": B, "reported_by": T, "created_at": T,
                                 "decided_by": T, "decided_at": T, "decider_role": T, "decision_reason": T,
                                 "decision_reference": T, "same_person": B, "decision_id": T}, []),
    "exceedance_decisions": ({"id": KEY, "customer_id": T, "exceedance_id": T, "pour_id": T, "decision": T,
                              "decider_id": T, "decider_name": T, "decider_role": T, "reason": T, "reference": T,
                              "same_person": B, "authority_recorded_by_person": B, "created_at": T}, []),
    "cylinder_tests": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "grade": T,
                        "specimen_type": T, "sampling_date": T, "age_days": I, "average_strength_nmm2": T,
                        "average_exact": T, "specimen_strengths_json": T, "specimens_json": T,
                        "specimen_count": I, "diameter_default_used": B, "height_default_used": B,
                        "is_superseded": B, "supersedes_test_id": T, "superseded_by": T, "version": I,
                        "correction_field": T, "correction_reason": T, "created_by": T, "created_at": T}, []),
    "cylinder_test_corrections": ({"id": KEY, "customer_id": T, "test_id": T, "new_test_id": T, "field_name": T,
                                    "previous_value": T, "new_value": T, "reason": T, "corrected_by": T,
                                    "created_at": T}, []),
    "strength_acceptances": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "grade": T,
                              "status": T, "rolling_average": T, "check1_pass": B, "check2_pass": B,
                              "failing_test_ids_json": T, "ncr_id": T, "min_single_allowed": T,
                              "tests_count": I, "created_by": T, "created_at": T}, []),
    "nonconformances": ({"id": KEY, "customer_id": T, "project_id": T, "pour_id": T, "inspection_request_id": T,
                         "cylinder_test_id": T, "ncr_number": T, "location": T, "requirement_quoted": T,
                         "observation_date": T, "observation_text": T, "defect_type": T, "work_type": T,
                         "supplier_name": T, "evidence_file_ids_json": T, "severity": T, "required_action": T,
                         "disposition": T, "client_waiver_required": B, "client_waiver_reference": T,
                         "possible_cause": T, "possible_cause_is_hypothesis": B, "status": T,
                         "verification_record": T, "closed_at": T, "recurrence_risk_id": T, "created_by": T,
                         "created_at": T, "updated_at": T}, [["customer_id", "ncr_number"]]),
    "ncr_transitions": ({"id": KEY, "customer_id": T, "ncr_id": T, "from_status": T, "to_status": T, "note": T,
                         "disposition": T, "client_waiver_reference": T, "verification_record": T,
                         "possible_cause": T, "actor_id": T, "actor_role": T, "same_person": B,
                         "created_at": T}, []),
    "ncr_corrections": ({"id": KEY, "customer_id": T, "ncr_id": T, "field_name": T, "previous_value": T,
                         "new_value": T, "reason": T, "corrected_by": T, "created_at": T,
                         "disposition_reapproval_required": B}, []),
    "recurrence_risks": ({"id": KEY, "customer_id": T, "defect_type": T, "work_type": T, "supplier_name": T,
                          "occurrence_count": I, "ncr_ids_json": T, "risk_level": T, "created_at": T,
                          "updated_at": T}, []),
    "reconciliations": ({"id": KEY, "customer_id": T, "pour_id": T, "project_id": T, "planned_volume_m3": T,
                         "volume_poured_m3": T, "difference_m3": T, "difference_percent": T,
                         "deviation_grade": T, "ncr_id": T, "requires_inspection": B, "requires_reason": B,
                         "deviation_reason": T, "created_by": T, "created_at": T}, []),
    "pour_corrections": ({"id": KEY, "customer_id": T, "pour_id": T, "field_name": T, "previous_value": T,
                          "new_value": T, "reason": T, "corrected_by": T, "created_at": T,
                          "recalculated_json": T, "approval_reopened": B}, []),
    "closures": ({"id": KEY, "customer_id": T, "pour_id": T, "closed_by": T, "closed_at": T, "note": T,
                  "same_person": B, "is_current": B}, []),
    "reopenings": ({"id": KEY, "customer_id": T, "pour_id": T, "previous_closure_id": T, "reason": T,
                    "reopened_by": T, "reopened_at": T}, []),
    "diaries": ({"id": KEY, "customer_id": T, "project_id": T, "site_name": T, "diary_date": T, "weather": T,
                 "labour_and_plant": T, "activities": T, "deliveries": T, "instructions": T, "visitors": T,
                 "delays_json": T, "incidents": T, "things_to_confirm_json": T, "status": T, "closed_at": T,
                 "closed_by": T, "close_note": T, "created_by": T, "created_at": T, "updated_at": T}, []),
    "diary_confirmations": ({"id": KEY, "customer_id": T, "diary_id": T, "item": T, "answer": T,
                             "answered_on": T, "answered_by": T, "created_at": T}, []),
    "diary_corrections": ({"id": KEY, "customer_id": T, "diary_id": T, "field_name": T, "previous_value": T,
                           "new_value": T, "reason": T, "corrected_by": T, "created_at": T}, []),
    "evidence_files": ({"id": KEY, "customer_id": T, "project_id": T, "record_type": T, "record_id": T,
                        "storage_file_id": T, "original_filename": T, "sha256": T, "size_bytes": I,
                        "description": T, "uploaded_by": T, "uploaded_by_name": T, "uploaded_at": T,
                        "expires_on": T, "used_before_count": I, "previous_evidence_id": T, "is_current": B,
                        "replaced_by": T, "replacement_reason": T}, []),
    "documents": ({"id": KEY, "customer_id": T, "project_id": T, "title": T, "document_type": T,
                   "original_filename": T, "storage_file_id": T, "sha256": T, "size_bytes": I, "page_count": I,
                   "pages_without_text_json": T, "indexed_passages": I, "incomplete_note": T,
                   "is_authority_file": B, "authority_name": T, "uploaded_by": T, "uploaded_at": T}, []),
    "document_passages": ({"id": KEY, "customer_id": T, "project_id": T, "document_id": T, "page": I,
                           "section": T, "text": T, "passage_index": I, "vector_id": T}, []),
    "notices": ({"id": KEY, "customer_id": T, "recipient_user_id": T, "recipient_email": T, "kind": T,
                 "subject": T, "message": T, "status": T, "delivery_state": T, "channel": T,
                 "block_notice_id": T, "attempts": I, "last_error": T, "created_at": T, "sent_at": T,
                 "read_at": T, "idempotency_key": T}, []),
    "escalation_events": ({"id": KEY, "customer_id": T, "event_type": T, "record_id": T, "created_at": T}, []),
    "escalation_runs": ({"id": KEY, "customer_id": T, "idempotency_key": T, "response_json": T, "created_at": T}, []),
    "assistant_turns": ({"id": KEY, "customer_id": T, "project_id": T, "user_id": T, "question": T, "answer": T,
                         "sources_json": T, "removed_json": T, "ai_connected": B, "status": T, "reason": T,
                         "created_at": T}, []),
}


def _add_new_columns(db: Any) -> None:
    """Additive migration for installations created before a column was introduced."""
    engine = getattr(db, "engine", None)
    if engine is None:
        return
    try:
        from sqlalchemy import inspect, text
        insp = inspect(engine)
        if "documents" not in set(insp.get_table_names()):
            return
        names = {c["name"] for c in insp.get_columns("documents")}
        if "incomplete_note" not in names:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE documents ADD COLUMN incomplete_note TEXT"))
    except Exception:
        pass


def ensure_schema(db: Any) -> list[str]:
    created = []
    for name, (columns, unique) in TABLES.items():
        if db.create_table(name, columns, unique or None):
            created.append(name)
    _add_new_columns(db)
    return created
