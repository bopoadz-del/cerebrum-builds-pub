"""S12 domain outcomes performed through execute_action.

CRUD, list, queue process, refusal, idempotency, unauthorized, and
missing-field rejection are kernel ActionSpecs. HTTP ok:true is not
acceptance. LLM-authored route bodies are forbidden on this path.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app import store, work_queue
from app.cerebrum_product_kernel.contract.models import (
    ActionContext,
    ActionOutcome,
    ActionSpec,
    ActionStatus,
)
from app.cerebrum_product_kernel.contract.runtime import execute_action

SPECS: Dict[str, Dict[str, Any]] = {'interim_payment_certificates': {'entity': 'interim_payment_certificates', 'fields': [{'name': 'certificate_number', 'type': 'str', 'required': True}, {'name': 'contract_reference', 'type': 'str', 'required': True}, {'name': 'certificate_period', 'type': 'str', 'required': False}, {'name': 'valuation_date', 'type': 'str', 'required': False}, {'name': 'completion_date', 'type': 'str', 'required': False}, {'name': 'boq_lines', 'type': 'str', 'required': False}, {'name': 'measured_amount', 'type': 'float', 'required': False}, {'name': 'previously_certified_amount', 'type': 'float', 'required': False}, {'name': 'gross_amount', 'type': 'float', 'required': False}, {'name': 'retention_amount', 'type': 'float', 'required': False}, {'name': 'retention_balance', 'type': 'float', 'required': False}, {'name': 'delay_damages_amount', 'type': 'float', 'required': False}, {'name': 'vat_amount', 'type': 'float', 'required': False}, {'name': 'net_amount', 'type': 'float', 'required': False}, {'name': 'status', 'type': 'str', 'required': False, 'allowed_values': ['draft', 'submitted', 'reviewed', 'approved', 'issued', 'client_responded', 'rejected']}, {'name': 'status_trail', 'type': 'str', 'required': False}, {'name': 'certificate_action', 'type': 'str', 'required': False, 'allowed_values': ['raise', 'review', 'approve', 'issue', 'record_response']}, {'name': 'actor', 'type': 'str', 'required': False}, {'name': 'actor_role', 'type': 'str', 'required': False, 'allowed_values': ['contracts_manager', 'quantity_surveyor', 'site_engineer', 'finance', 'client_reviewer']}, {'name': 'client_reviewer', 'type': 'str', 'required': False}, {'name': 'client_response', 'type': 'str', 'required': False, 'allowed_values': ['pending', 'accepted', 'accepted_with_comments', 'rejected']}, {'name': 'signoff_status', 'type': 'str', 'required': False}, {'name': 'note', 'type': 'str', 'required': False}, {'name': 'retention_authority_label', 'type': 'str', 'required': False}, {'name': 'delay_damages_authority_label', 'type': 'str', 'required': False}, {'name': 'vat_authority_label', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'commercial_settings_control': {'entity': 'commercial_settings_control', 'fields': [{'name': 'contract_reference', 'type': 'str', 'required': True}, {'name': 'retention_percentage', 'type': 'float', 'required': False, 'min': 0, 'max': 1}, {'name': 'retention_cap', 'type': 'float', 'required': False}, {'name': 'retention_release_trigger', 'type': 'str', 'required': False, 'allowed_values': ['on_issue', 'half_release', 'final_release']}, {'name': 'retention_half_release_fraction', 'type': 'float', 'required': False}, {'name': 'delay_damages_rate', 'type': 'float', 'required': False}, {'name': 'delay_damages_cap', 'type': 'float', 'required': False}, {'name': 'delay_damages_grace_days', 'type': 'int', 'required': False}, {'name': 'vat_enabled', 'type': 'bool', 'required': False}, {'name': 'vat_rate', 'type': 'float', 'required': False}, {'name': 'actor_role', 'type': 'str', 'required': False, 'allowed_values': ['contracts_manager', 'quantity_surveyor', 'site_engineer', 'finance', 'client_reviewer']}, {'name': 'configured', 'type': 'bool', 'required': False}, {'name': 'settings_source', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}, {'name': 'settings_fingerprint', 'type': 'str', 'required': False}, {'name': 'retention_release_policy', 'type': 'str', 'required': False}, {'name': 'retention_release_share', 'type': 'float', 'required': False}, {'name': 'vat_applicable', 'type': 'bool', 'required': False}]}, 'retention_ledger': {'entity': 'retention_ledger', 'fields': [{'name': 'contract_reference', 'type': 'str', 'required': True}, {'name': 'certificate_reference', 'type': 'str', 'required': False}, {'name': 'certified_amount', 'type': 'float', 'required': False}, {'name': 'retention_percentage', 'type': 'float', 'required': False, 'min': 0, 'max': 1}, {'name': 'retention_withheld', 'type': 'float', 'required': False}, {'name': 'retention_released', 'type': 'float', 'required': False}, {'name': 'retention_balance', 'type': 'float', 'required': False}, {'name': 'previous_balance', 'type': 'float', 'required': False}, {'name': 'retention_cap', 'type': 'float', 'required': False}, {'name': 'release_trigger', 'type': 'str', 'required': False, 'allowed_values': ['on_issue', 'half_release', 'final_release']}, {'name': 'cap_applied', 'type': 'bool', 'required': False}, {'name': 'ledger_action', 'type': 'str', 'required': False, 'allowed_values': ['calculate', 'release']}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'delay_damages_deduction': {'entity': 'delay_damages_deduction', 'fields': [{'name': 'contract_reference', 'type': 'str', 'required': True}, {'name': 'certificate_reference', 'type': 'str', 'required': False}, {'name': 'completion_date', 'type': 'str', 'required': False}, {'name': 'period_end_date', 'type': 'str', 'required': False}, {'name': 'delay_damages_rate', 'type': 'float', 'required': False}, {'name': 'delay_damages_cap', 'type': 'float', 'required': False}, {'name': 'previously_deducted', 'type': 'float', 'required': False}, {'name': 'days_late', 'type': 'int', 'required': False}, {'name': 'deduction_amount', 'type': 'float', 'required': False}, {'name': 'cap_reached', 'type': 'bool', 'required': False}, {'name': 'traced_completion_date', 'type': 'str', 'required': False}, {'name': 'deduction_action', 'type': 'str', 'required': False, 'allowed_values': ['calculate']}, {'name': 'damages_due', 'type': 'float', 'required': False}, {'name': 'incremental_due', 'type': 'float', 'required': False}, {'name': 'cap_remaining', 'type': 'float', 'required': False}, {'name': 'cap_remaining_after', 'type': 'float', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'client_reviewer_signoff': {'entity': 'client_reviewer_signoff', 'fields': [{'name': 'certificate_reference', 'type': 'str', 'required': True}, {'name': 'client_reviewer', 'type': 'str', 'required': False}, {'name': 'signoff_decision', 'type': 'str', 'required': False, 'allowed_values': ['pending', 'accepted', 'accepted_with_comments', 'rejected']}, {'name': 'response_note', 'type': 'str', 'required': False}, {'name': 'routed_at', 'type': 'str', 'required': False}, {'name': 'responded_at', 'type': 'str', 'required': False}, {'name': 'channel', 'type': 'str', 'required': False}, {'name': 'signoff_action', 'type': 'str', 'required': False, 'allowed_values': ['route', 'record_response']}, {'name': 'response_state', 'type': 'str', 'required': False}, {'name': 'delivery_status', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'role_based_permissions': {'entity': 'role_based_permissions', 'fields': [{'name': 'member_name', 'type': 'str', 'required': True}, {'name': 'member_role', 'type': 'str', 'required': False, 'allowed_values': ['contracts_manager', 'quantity_surveyor', 'site_engineer', 'finance', 'client_reviewer']}, {'name': 'resource', 'type': 'str', 'required': False}, {'name': 'requested_permission', 'type': 'str', 'required': False, 'allowed_values': ['raise', 'review', 'approve', 'issue', 'configure', 'respond', 'view', 'export']}, {'name': 'allowed', 'type': 'bool', 'required': False}, {'name': 'permission_action', 'type': 'str', 'required': False, 'allowed_values': ['check']}, {'name': 'role_known', 'type': 'bool', 'required': False}, {'name': 'decision', 'type': 'str', 'required': False}, {'name': 'permissions', 'type': 'str', 'required': False}, {'name': 'permission_matrix', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'contract_document_grounding': {'entity': 'contract_document_grounding', 'fields': [{'name': 'document_id', 'type': 'str', 'required': False}, {'name': 'document_type', 'type': 'str', 'required': False, 'allowed_values': ['conditions_of_contract', 'bill_of_quantities', 'other']}, {'name': 'filename', 'type': 'str', 'required': False}, {'name': 'source_text', 'type': 'str', 'required': False}, {'name': 'content_hash', 'type': 'str', 'required': False}, {'name': 'clause_reference', 'type': 'str', 'required': False}, {'name': 'clause_text', 'type': 'str', 'required': False}, {'name': 'answer', 'type': 'str', 'required': False}, {'name': 'extracted_clauses', 'type': 'str', 'required': False}, {'name': 'grounding_action', 'type': 'str', 'required': False, 'allowed_values': ['ingest', 'query']}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'certificate_view_and_export': {'entity': 'certificate_view_and_export', 'fields': [{'name': 'certificate_reference', 'type': 'str', 'required': True}, {'name': 'export_format', 'type': 'str', 'required': False, 'allowed_values': ['json', 'csv', 'html']}, {'name': 'include_retention', 'type': 'bool', 'required': False}, {'name': 'include_delay_damages', 'type': 'bool', 'required': False}, {'name': 'content_type', 'type': 'str', 'required': False}, {'name': 'export_content', 'type': 'str', 'required': False}, {'name': 'generated_at', 'type': 'str', 'required': False}, {'name': 'export_action', 'type': 'str', 'required': False, 'allowed_values': ['view', 'export']}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'audit': {'entity': 'audit', 'fields': [{'name': 'event', 'type': 'str', 'required': True}, {'name': 'entity', 'type': 'str', 'required': False}, {'name': 'actor', 'type': 'str', 'required': False}, {'name': 'detail', 'type': 'str', 'required': False}, {'name': 'audit_action', 'type': 'str', 'required': False, 'allowed_values': ['log', 'query', 'export', 'verify_chain', 'get_stats']}, {'name': 'entries', 'type': 'str', 'required': False}, {'name': 'entry_id', 'type': 'str', 'required': False}, {'name': 'ledger_count', 'type': 'int', 'required': False}, {'name': 'chain_verified', 'type': 'bool', 'required': False}, {'name': 'payload_hash', 'type': 'str', 'required': False}, {'name': 'chain_hash', 'type': 'str', 'required': False}, {'name': 'request_hash', 'type': 'str', 'required': False}, {'name': 'records_walked', 'type': 'int', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'billing': {'entity': 'billing', 'fields': [{'name': 'certificate_reference', 'type': 'str', 'required': False}, {'name': 'amount', 'type': 'float', 'required': False}, {'name': 'currency', 'type': 'str', 'required': False}, {'name': 'certificates_billed', 'type': 'int', 'required': False}, {'name': 'usage_units', 'type': 'int', 'required': False}, {'name': 'customer_reference', 'type': 'str', 'required': False}, {'name': 'billing_action', 'type': 'str', 'required': False, 'allowed_values': ['record_usage', 'check_quota']}, {'name': 'quota_remaining', 'type': 'float', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'code': {'entity': 'code', 'fields': [{'name': 'snippet', 'type': 'str', 'required': False}, {'name': 'language', 'type': 'str', 'required': False}, {'name': 'code_action', 'type': 'str', 'required': False, 'allowed_values': ['analyze']}, {'name': 'analysis', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'construction': {'entity': 'construction', 'fields': [{'name': 'document_text', 'type': 'str', 'required': False}, {'name': 'analysis_type', 'type': 'str', 'required': False, 'allowed_values': ['generic', 'contract', 'payment', 'drawing', 'specification', 'schedule']}, {'name': 'findings', 'type': 'str', 'required': False}, {'name': 'quantities', 'type': 'str', 'required': False}, {'name': 'construction_action', 'type': 'str', 'required': False, 'allowed_values': ['analyze']}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'review': {'entity': 'review', 'fields': [{'name': 'certificate_reference', 'type': 'str', 'required': False}, {'name': 'reviewer', 'type': 'str', 'required': False}, {'name': 'rating', 'type': 'int', 'required': False, 'min': 1, 'max': 5}, {'name': 'review_text', 'type': 'str', 'required': False}, {'name': 'review_action', 'type': 'str', 'required': False, 'allowed_values': ['get_reviews', 'submit_review', 'get_rating', 'verify_purchase', 'get_user_reviews']}, {'name': 'review_id', 'type': 'str', 'required': False}, {'name': 'submitted', 'type': 'bool', 'required': False}, {'name': 'reviews', 'type': 'str', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}, 'team': {'entity': 'team', 'fields': [{'name': 'member_name', 'type': 'str', 'required': False}, {'name': 'member_role', 'type': 'str', 'required': False, 'allowed_values': ['contracts_manager', 'quantity_surveyor', 'site_engineer', 'finance', 'client_reviewer']}, {'name': 'email', 'type': 'email', 'required': False}, {'name': 'team_name', 'type': 'str', 'required': False}, {'name': 'team_action', 'type': 'str', 'required': False, 'allowed_values': ['list_teams', 'create_team', 'get_team', 'get_members', 'invite_member', 'set_role', 'remove_member', 'accept_invitation', 'check_permission']}, {'name': 'team_id', 'type': 'str', 'required': False}, {'name': 'block_role', 'type': 'str', 'required': False}, {'name': 'target_member', 'type': 'str', 'required': False}, {'name': 'created', 'type': 'bool', 'required': False}, {'name': 'invited', 'type': 'bool', 'required': False}, {'name': 'updated', 'type': 'bool', 'required': False}, {'name': 'invitation_token', 'type': 'str', 'required': False}, {'name': 'member_count', 'type': 'int', 'required': False}, {'name': 'authority_label', 'type': 'str', 'required': False}]}}
DEFAULT_CAPABILITY = 'audit'
DEFAULT_ENTITY = 'audit'
SAMPLE = {'event': 's10-row', 'entity': 's10-row', 'actor': 's10-row', 'detail': 's10-row', 'audit_action': 'log', 'entries': 's10-row', 'entry_id': 's10-row', 'ledger_count': 1, 'chain_verified': True, 'payload_hash': 's10-row', 'chain_hash': 's10-row', 'request_hash': 's10-row', 'records_walked': 1, 'authority_label': 's10-row'}

WRITE_PERMISSION = 'product.write'
READ_PERMISSION = 'product.read'
PROCESS_PERMISSION = 'product.process'

OUTCOME_CREATE_PERSISTS = 'create_persists'
OUTCOME_READ_RETURNS_PERSISTED = 'read_returns_persisted'
OUTCOME_UPDATE_PERSISTS = 'update_persists'
OUTCOME_DELETE_PERSISTS = 'delete_persists'
OUTCOME_LIST_ONLY_PERSISTED = 'list_only_persisted'
OUTCOME_QUEUE_ITEM_PROCESSED = 'queue_item_processed'
OUTCOME_REFUSED_ACTION_ERRORS = 'refused_action_errors'
OUTCOME_IDEMPOTENT_DUPLICATE_SAFE = 'idempotent_duplicate_safe'
OUTCOME_UNAUTHORIZED_REJECTED = 'unauthorized_rejected'
OUTCOME_MISSING_FIELD_REJECTED = 'missing_field_rejected'

OUTCOMES = (
    OUTCOME_CREATE_PERSISTS,
    OUTCOME_READ_RETURNS_PERSISTED,
    OUTCOME_UPDATE_PERSISTS,
    OUTCOME_DELETE_PERSISTS,
    OUTCOME_LIST_ONLY_PERSISTED,
    OUTCOME_QUEUE_ITEM_PROCESSED,
    OUTCOME_REFUSED_ACTION_ERRORS,
    OUTCOME_IDEMPOTENT_DUPLICATE_SAFE,
    OUTCOME_UNAUTHORIZED_REJECTED,
    OUTCOME_MISSING_FIELD_REJECTED,
)

WRITE_OPS = frozenset({"create", "update", "delete", "enqueue", "refuse"})
READ_OPS = frozenset({"read", "list"})


def entity_of(capability_id: str) -> str:
    resolved = str(capability_id or DEFAULT_CAPABILITY)
    spec = SPECS.get(resolved)
    if spec is None:
        raise ValueError(f"unknown capability_id: {resolved}")
    return str(spec.get("entity") or resolved.replace("-", "_"))


def fields_of(capability_id: str) -> List[Dict[str, Any]]:
    resolved = str(capability_id or DEFAULT_CAPABILITY)
    spec = SPECS.get(resolved)
    if spec is None:
        raise ValueError(f"unknown capability_id: {resolved}")
    return list(spec.get("fields") or [])


def sample_payload(capability_id: str) -> Dict[str, Any]:
    if capability_id == DEFAULT_CAPABILITY and SAMPLE:
        return dict(SAMPLE)
    payload: Dict[str, Any] = {}
    for field in fields_of(capability_id):
        name = field["name"]
        allowed = field.get("allowed_values") or []
        ftype = field.get("type") or "str"
        if allowed:
            payload[name] = allowed[0]
        elif ftype == "int":
            payload[name] = int(field["min"]) if field.get("min") is not None else 1
        elif ftype == "float":
            payload[name] = float(field["min"]) if field.get("min") is not None else 1.5
        elif ftype == "bool":
            payload[name] = True
        else:
            payload[name] = "s12-row"
    return payload


def required_field_names(capability_id: str) -> List[str]:
    return [f["name"] for f in fields_of(capability_id) if f.get("required")]


def enum_field(capability_id: str) -> tuple[str, List[Any]] | None:
    for field in fields_of(capability_id):
        allowed = field.get("allowed_values") or []
        if len(allowed) >= 1:
            return field["name"], list(allowed)
    return None


def record_fields(capability_id: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    names = {f["name"] for f in fields_of(capability_id)}
    return {k: arguments[k] for k in names if k in arguments}


def _json_type(ftype: str) -> str:
    return {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}.get(
        ftype, "string"
    )


def input_schema_for(op: str, capability_id: str) -> Dict[str, Any]:
    properties: Dict[str, Any] = {
        "capability_id": {"type": "string"},
        "idempotency_key": {"type": "string"},
        "id": {"type": "integer"},
        "q": {"type": "string"},
        "payload": {"type": "object"},
        "reason": {"type": "string"},
    }
    required: List[str] = []
    if op in {"create", "update", "read", "delete", "list", "enqueue"}:
        required.append("capability_id")
    if op in {"read", "update", "delete"}:
        required.append("id")
    if op == "process":
        required = ["id"]
    if op == "refuse":
        required = ["reason"]
    if op in {"create", "update"}:
        for field in fields_of(capability_id):
            prop: Dict[str, Any] = {"type": _json_type(field.get("type") or "str")}
            if field.get("allowed_values"):
                prop["enum"] = list(field["allowed_values"])
            properties[field["name"]] = prop
            if op == "create" and field.get("required"):
                required.append(field["name"])
    return {"type": "object", "properties": properties, "required": required}


def authorized_context() -> ActionContext:
    return ActionContext(
        user_id="operator",
        tenant_id="local",
        organisation_id="local",
        project_id="local",
        permissions=[WRITE_PERMISSION, READ_PERMISSION, PROCESS_PERMISSION],
        allowed_domains=["product"],
    )


def unauthorized_context() -> ActionContext:
    return ActionContext(
        user_id="stranger",
        tenant_id="local",
        organisation_id="local",
        project_id="local",
        permissions=[],
        allowed_domains=["product"],
    )


def _permissions_for(op: str) -> List[str]:
    if op in WRITE_OPS:
        return [WRITE_PERMISSION]
    if op == "process":
        return [PROCESS_PERMISSION]
    return [READ_PERMISSION]


async def _handle_create(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    entity = entity_of(capability_id)
    key = arguments.get("idempotency_key")
    if key:
        hit = work_queue.recall(str(key))
        if hit:
            row = store.get(hit["entity"], int(hit["record_id"]), tenant_id=_context.tenant_id)
            if row is not None:
                return ActionOutcome.success({"stored": row, "replayed": True})
    stored = store.save(entity, record_fields(capability_id, arguments), tenant_id=_context.tenant_id)
    if key:
        work_queue.remember(str(key), entity, int(stored["id"]))
    return ActionOutcome.success({"stored": stored, "replayed": False})


async def _handle_read(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    row = store.get(entity_of(capability_id), int(arguments["id"]), tenant_id=_context.tenant_id)
    if row is None:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="not_found",
            error_message="record not found",
        )
    return ActionOutcome.success({"stored": row})


async def _handle_update(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    entity = entity_of(capability_id)
    current = store.get(entity, int(arguments["id"]), tenant_id=_context.tenant_id)
    if current is None:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="not_found",
            error_message="record not found",
        )
    merged = {**current, **record_fields(capability_id, arguments)}
    updated = store.update(entity, int(arguments["id"]), merged, tenant_id=_context.tenant_id)
    if updated is None:
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="update_failed",
            error_message="update did not persist",
        )
    return ActionOutcome.success({"stored": updated})


async def _handle_delete(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    removed = store.delete(entity_of(capability_id), int(arguments["id"]), tenant_id=_context.tenant_id)
    if not removed:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="not_found",
            error_message="record not found",
        )
    return ActionOutcome.success({"deleted": True, "id": int(arguments["id"])})


async def _handle_list(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    items = store.list_all(entity_of(capability_id), tenant_id=_context.tenant_id)
    query = arguments.get("q")
    if query:
        needle = str(query)
        items = [item for item in items if needle in json_blob(item)]
    return ActionOutcome.success({"items": items})


async def _handle_enqueue(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    capability_id = str(arguments.get("capability_id") or DEFAULT_CAPABILITY)
    payload = arguments.get("payload")
    if not isinstance(payload, dict):
        payload = record_fields(capability_id, arguments) or sample_payload(capability_id)
    item = work_queue.enqueue(
        capability_id,
        payload,
        idempotency_key=arguments.get("idempotency_key"),
        tenant_id=_context.tenant_id,
    )
    if item.get("status") != work_queue.PENDING:
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="hollow_queue",
            error_message="enqueue did not persist a pending item",
        )
    return ActionOutcome.success({"item": item})


async def _handle_process(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    item_id = int(arguments["id"])
    claimed = work_queue.claim_pending(item_id, tenant_id=_context.tenant_id)
    if claimed is None:
        item = work_queue.get(item_id, tenant_id=_context.tenant_id)
        if item is None:
            return ActionOutcome(
                status=ActionStatus.VALIDATION_ERROR,
                error_code="not_found",
                error_message="queue item not found",
            )
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="not_pending",
            error_message="queue item is not pending",
            output={"item": item},
        )
    from app.kernel_bridge import spec_for

    payload = claimed.get("payload") if isinstance(claimed.get("payload"), dict) else {}
    # Phase 2 §0.2: the queue item carries its own tenant (stored at
    # enqueue from the authenticated principal). Processing runs the
    # capability as that tenant -- never as the caller, and never
    # through the HTTP-only product_context(request) helper.
    tenant_id = str(claimed.get("tenant_id") or "")
    if not tenant_id:
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="tenantless_queue_item",
            error_message="queue item has no tenant_id",
        )
    process_context = ActionContext(
        user_id=tenant_id,
        tenant_id=tenant_id,
        organisation_id=tenant_id,
        project_id=tenant_id,
        permissions=[PROCESS_PERMISSION],
        allowed_domains=["product"],
    )
    result = await execute_action(
        spec_for(claimed["capability_id"]),
        process_context,
        payload,
    )
    status = (
        work_queue.PROCESSED
        if result.status == ActionStatus.SUCCESS
        else work_queue.FAILED
    )
    marked = work_queue.mark(
        int(claimed["id"]),
        status,
        result.to_dict(),
        from_status=work_queue.PROCESSING,
    )
    if marked is None or marked.get("status") in {work_queue.PENDING, work_queue.PROCESSING}:
        return ActionOutcome(
            status=ActionStatus.EXECUTION_ERROR,
            error_code="hollow_queue",
            error_message="process did not change the persisted queue status",
        )
    return ActionOutcome.success({"item": marked, "result": result.to_dict()})


async def _handle_refuse(_context: ActionContext, arguments: Dict[str, Any]) -> ActionOutcome:
    return ActionOutcome(
        status=ActionStatus.VALIDATION_ERROR,
        error_code="refused",
        error_message=str(arguments.get("reason") or "refused"),
    )


HANDLERS = {
    "create": _handle_create,
    "read": _handle_read,
    "update": _handle_update,
    "delete": _handle_delete,
    "list": _handle_list,
    "enqueue": _handle_enqueue,
    "process": _handle_process,
    "refuse": _handle_refuse,
}


def spec_for_op(op: str, capability_id: str) -> ActionSpec:
    if op not in HANDLERS:
        raise ValueError(f"unknown domain op: {op}")
    return ActionSpec(
        action_id=f"product.{op}",
        domain="product",
        name=op,
        description=f"S12 {op} for {capability_id}",
        input_schema=input_schema_for(op, capability_id),
        output_schema={},
        required_context=[],
        permissions=_permissions_for(op),
        read_only=op in READ_OPS,
        handler=HANDLERS[op],
    )


async def perform(
    op: str,
    capability_id: str,
    arguments: Optional[Dict[str, Any]] = None,
    *,
    context: Optional[ActionContext] = None,
) -> Dict[str, Any]:
    resolved = capability_id or DEFAULT_CAPABILITY
    if resolved not in SPECS:
        return ActionOutcome(
            status=ActionStatus.VALIDATION_ERROR,
            error_code="unknown_capability",
            error_message=f"unknown capability_id: {resolved}",
        ).to_dict()
    payload = dict(arguments or {})
    if op != "process" and op != "refuse":
        payload["capability_id"] = resolved
    result = await execute_action(
        spec_for_op(op, resolved),
        context or authorized_context(),
        payload,
    )
    return result.to_dict()


def json_blob(value: Any) -> str:
    import json

    return json.dumps(value, sort_keys=True, default=str)


def _ok_true(result: Dict[str, Any]) -> bool:
    return result.get("ok") is True or result.get("status") == "success"


def _record(status: str, **detail: Any) -> Dict[str, Any]:
    return {"status": status, **detail}


async def perform_all(capability_id: Optional[str] = None) -> Dict[str, Any]:
    """Perform every named outcome through execute_action. No HTTP ok:true."""
    cap = capability_id or DEFAULT_CAPABILITY
    entity = entity_of(cap)
    sample = sample_payload(cap)
    ctx = authorized_context()
    outcomes: Dict[str, Any] = {}

    created = await perform("create", cap, dict(sample), context=ctx)
    stored = (created.get("output") or {}).get("stored") or {}
    fetched = store.get(entity, stored["id"], tenant_id=ctx.tenant_id) if stored.get("id") is not None else None
    if created.get("status") == "success" and fetched is not None:
        field_ok = all(fetched.get(k) == sample[k] for k in sample)
        outcomes[OUTCOME_CREATE_PERSISTS] = _record(
            "performed" if field_ok else "failed",
            id=stored.get("id"),
            fields_match=field_ok,
        )
    else:
        outcomes[OUTCOME_CREATE_PERSISTS] = _record(
            "failed", error=created.get("error_message") or created.get("status")
        )

    read = await perform("read", cap, {"id": stored.get("id")}, context=ctx)
    read_row = (read.get("output") or {}).get("stored") or {}
    if (
        read.get("status") == "success"
        and stored.get("id") is not None
        and read_row.get("id") == stored.get("id")
    ):
        outcomes[OUTCOME_READ_RETURNS_PERSISTED] = _record(
            "performed", id=read_row.get("id")
        )
    else:
        outcomes[OUTCOME_READ_RETURNS_PERSISTED] = _record(
            "failed", error=read.get("error_message") or read.get("status")
        )

    mutated = dict(sample)
    enum = enum_field(cap)
    if enum and len(enum[1]) > 1:
        mutated[enum[0]] = enum[1][1]
    elif "quantity" in mutated and isinstance(mutated["quantity"], int):
        mutated["quantity"] = int(mutated["quantity"]) + 1
    elif "reference" in mutated:
        mutated["reference"] = str(mutated["reference"]) + "-upd"
    else:
        first = next(iter(mutated), None)
        if first and isinstance(mutated[first], str):
            mutated[first] = str(mutated[first]) + "-upd"
    updated = await perform(
        "update", cap, {**mutated, "id": stored.get("id")}, context=ctx
    )
    after = store.get(entity, stored["id"], tenant_id=ctx.tenant_id) if stored.get("id") is not None else None
    update_ok = (
        updated.get("status") == "success"
        and after is not None
        and all(after.get(k) == mutated[k] for k in mutated)
    )
    outcomes[OUTCOME_UPDATE_PERSISTS] = _record(
        "performed" if update_ok else "failed",
        error=None if update_ok else (updated.get("error_message") or "update did not persist"),
    )

    listed = await perform("list", cap, {}, context=ctx)
    listed_ids = {
        item.get("id")
        for item in (listed.get("output") or {}).get("items") or []
    }
    persisted_ids = {row["id"] for row in store.list_all(entity, tenant_id=ctx.tenant_id)}
    list_ok = (
        listed.get("status") == "success"
        and listed_ids == persisted_ids
        and stored.get("id") in listed_ids
    )
    outcomes[OUTCOME_LIST_ONLY_PERSISTED] = _record(
        "performed" if list_ok else "failed",
        listed=sorted(x for x in listed_ids if x is not None),
        persisted=sorted(persisted_ids),
    )

    enq = await perform("enqueue", cap, {"payload": dict(sample)}, context=ctx)
    item = (enq.get("output") or {}).get("item") or {}
    before_status = item.get("status")
    proc = await perform("process", cap, {"id": item.get("id")}, context=ctx)
    after_item = (proc.get("output") or {}).get("item") or work_queue.get(item["id"]) if item.get("id") else {}
    queue_ok = (
        enq.get("status") == "success"
        and before_status == work_queue.PENDING
        and proc.get("status") == "success"
        and after_item
        and after_item.get("status") in {work_queue.PROCESSED, work_queue.FAILED}
        and after_item.get("status") != before_status
        and after_item.get("result")
    )
    outcomes[OUTCOME_QUEUE_ITEM_PROCESSED] = _record(
        "performed" if queue_ok else "failed",
        before=before_status,
        after=(after_item or {}).get("status"),
        error=None if queue_ok else (proc.get("error_message") or "hollow queue"),
    )

    refused = await perform("refuse", cap, {"reason": "s12-refused"}, context=ctx)
    invalid = None
    if enum:
        bad = dict(sample)
        bad[enum[0]] = "__not_in_contract__"
        invalid = await perform("create", cap, bad, context=ctx)
    refuse_ok = (
        refused.get("status") != "success"
        and not _ok_true(refused)
        and refused.get("error_message")
        and (invalid is None or (invalid.get("status") != "success" and not _ok_true(invalid)))
    )
    outcomes[OUTCOME_REFUSED_ACTION_ERRORS] = _record(
        "performed" if refuse_ok else "failed",
        refused_status=refused.get("status"),
        invalid_status=(invalid or {}).get("status"),
    )

    key = "s12-idempotent"
    first = await perform(
        "create", cap, {**sample, "idempotency_key": key}, context=ctx
    )
    second = await perform(
        "create", cap, {**sample, "idempotency_key": key}, context=ctx
    )
    first_id = ((first.get("output") or {}).get("stored") or {}).get("id")
    second_id = ((second.get("output") or {}).get("stored") or {}).get("id")
    replayed = ((second.get("output") or {}).get("replayed")) is True
    idem_ok = (
        first.get("status") == "success"
        and second.get("status") == "success"
        and first_id is not None
        and first_id == second_id
        and replayed
    )
    outcomes[OUTCOME_IDEMPOTENT_DUPLICATE_SAFE] = _record(
        "performed" if idem_ok else "failed",
        first_id=first_id,
        second_id=second_id,
        replayed=replayed,
    )

    denied = await perform("create", cap, dict(sample), context=unauthorized_context())
    unauth_ok = (
        denied.get("status") == "permission_denied"
        and not _ok_true(denied)
        and denied.get("error_code") == "permission_denied"
    )
    outcomes[OUTCOME_UNAUTHORIZED_REJECTED] = _record(
        "performed" if unauth_ok else "failed",
        action_status=denied.get("status"),
        error_code=denied.get("error_code"),
    )

    required = required_field_names(cap)
    missing_name = required[0] if required else None
    if missing_name:
        incomplete = {k: v for k, v in sample.items() if k != missing_name}
        missing = await perform("create", cap, incomplete, context=ctx)
        missing_ok = (
            missing.get("status") == "validation_error"
            and not _ok_true(missing)
            and missing.get("error_code") == "invalid_input"
        )
        outcomes[OUTCOME_MISSING_FIELD_REJECTED] = _record(
            "performed" if missing_ok else "failed",
            field=missing_name,
            action_status=missing.get("status"),
            error=missing.get("error_message"),
        )
    else:
        outcomes[OUTCOME_MISSING_FIELD_REJECTED] = _record(
            "failed", error="capability contract declares no required field"
        )

    doomed = await perform("create", cap, dict(sample), context=ctx)
    doomed_id = ((doomed.get("output") or {}).get("stored") or {}).get("id")
    deleted = await perform("delete", cap, {"id": doomed_id}, context=ctx)
    gone = store.get(entity, doomed_id, tenant_id=ctx.tenant_id) if doomed_id is not None else "no-id"
    delete_ok = (
        doomed.get("status") == "success"
        and deleted.get("status") == "success"
        and gone is None
    )
    outcomes[OUTCOME_DELETE_PERSISTS] = _record(
        "performed" if delete_ok else "failed",
        id=doomed_id,
        remaining=gone,
    )

    failed = [name for name in OUTCOMES if outcomes.get(name, {}).get("status") != "performed"]
    return {
        "ok": not failed,
        "capability_id": cap,
        "entity": entity,
        "outcomes": outcomes,
        "failed": failed,
        "performed": [name for name in OUTCOMES if name not in failed],
        "kernel": "execute_action",
    }
