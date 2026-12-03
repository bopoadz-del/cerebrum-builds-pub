"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import interim_payment_certificates
    assert interim_payment_certificates.CAPABILITY_ID
    from app.actions import commercial_settings_control
    assert commercial_settings_control.CAPABILITY_ID
    from app.actions import retention_ledger
    assert retention_ledger.CAPABILITY_ID
    from app.actions import delay_damages_deduction
    assert delay_damages_deduction.CAPABILITY_ID
    from app.actions import client_reviewer_signoff
    assert client_reviewer_signoff.CAPABILITY_ID
    from app.actions import role_based_permissions
    assert role_based_permissions.CAPABILITY_ID
    from app.actions import contract_document_grounding
    assert contract_document_grounding.CAPABILITY_ID
    from app.actions import certificate_view_and_export
    assert certificate_view_and_export.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import billing
    assert billing.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import construction
    assert construction.CAPABILITY_ID
    from app.actions import review
    assert review.CAPABILITY_ID
    from app.actions import team
    assert team.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'auth', 'billing', 'code', 'config', 'construction', 'notification', 'review', 'team']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'billing': 'record_usage', 'config': 'get', 'notification': 'send', 'review': 'approve', 'team': 'create_team'}
    for block_id in ['audit', 'auth', 'billing', 'code', 'config', 'construction', 'notification', 'review', 'team']:
        try:
            result = execute(block_id, {}, action=actions.get(block_id))
        except RuntimeError as exc:
            # The block ran and refused the empty probe -- fine here;
            # the pilot test below demands Store-backed success.
            # An import error is never fine.
            assert "No module named" not in str(exc), (block_id, exc)
            assert "cannot import" not in str(exc), (block_id, exc)
        else:
            assert isinstance(result, dict), block_id


def test_kit_packs_present():
    """The download is a product tree: kits/ next to vendor/blocks."""
    from pathlib import Path as _Path
    kits = _Path(__file__).resolve().parents[1] / "kits"
    assert kits.is_dir(), "kits/ missing from the delivered platform"
    assert list(kits.glob("*/manifest.json")), "no kit pack manifests"


import json as _cap_json
import os as _cap_os


def _record_capability_failure(capability_id):
    """Factory suite only: note the capability this running test found
    failing (pytest names the test in PYTEST_CURRENT_TEST)."""
    path = _cap_os.environ.get('FACTORY_CAPABILITY_LOG')
    if not path or not capability_id:
        return
    running = _cap_os.environ.get("PYTEST_CURRENT_TEST") or ""
    test = running.rsplit(" (", 1)[0]
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(_cap_json.dumps({"test": test, "capability": str(capability_id)}) + "\n")
    except OSError:
        pass


def test_every_capability_handle_returns_mapping():
    """Code-phase: the coder wired handle() and it returns a dict.
    Store ok: False or a Store exception is not this gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    failures = []
    from app.actions import interim_payment_certificates
    try:
        out = interim_payment_certificates.handle({'certificate_number': 'sample', 'contract_reference': 'sample', 'certificate_period': 'sample', 'valuation_date': 'sample', 'completion_date': 'sample', 'boq_lines': 'sample', 'measured_amount': 1.5, 'previously_certified_amount': 1.5, 'gross_amount': 1.5, 'retention_amount': 1.5, 'retention_balance': 1.5, 'delay_damages_amount': 1.5, 'vat_amount': 1.5, 'net_amount': 1.5, 'status': 'draft', 'status_trail': 'sample', 'certificate_action': 'raise', 'actor': 'sample', 'actor_role': 'contracts_manager', 'client_reviewer': 'sample', 'client_response': 'pending', 'signoff_status': 'sample', 'note': 'sample', 'retention_authority_label': 'sample', 'delay_damages_authority_label': 'sample', 'vat_authority_label': 'sample', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('interim_payment_certificates handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('interim_payment_certificates')
    from app.actions import commercial_settings_control
    try:
        out = commercial_settings_control.handle({'contract_reference': 'sample', 'retention_percentage': 1.0, 'retention_cap': 1.5, 'retention_release_trigger': 'on_issue', 'retention_half_release_fraction': 1.5, 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'delay_damages_grace_days': 1, 'vat_enabled': True, 'vat_rate': 1.5, 'settings_action': 'set', 'configured': True, 'settings_source': 'sample', 'authority_label': 'sample', 'settings_fingerprint': 'sample', 'retention_release_policy': 'sample', 'retention_release_share': 1.5, 'vat_applicable': True})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('commercial_settings_control handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('commercial_settings_control')
    from app.actions import retention_ledger
    try:
        out = retention_ledger.handle({'contract_reference': 'sample', 'certificate_reference': 'sample', 'certified_amount': 1.5, 'retention_percentage': 1.0, 'retention_withheld': 1.5, 'retention_released': 1.5, 'retention_balance': 1.5, 'previous_balance': 1.5, 'retention_cap': 1.5, 'release_trigger': 'on_issue', 'cap_applied': True, 'ledger_action': 'calculate', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('retention_ledger handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('retention_ledger')
    from app.actions import delay_damages_deduction
    try:
        out = delay_damages_deduction.handle({'contract_reference': 'sample', 'certificate_reference': 'sample', 'completion_date': 'sample', 'period_end_date': 'sample', 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'previously_deducted': 1.5, 'days_late': 1, 'deduction_amount': 1.5, 'cap_reached': True, 'traced_completion_date': 'sample', 'deduction_action': 'calculate', 'damages_due': 1.5, 'incremental_due': 1.5, 'cap_remaining': 1.5, 'cap_remaining_after': 1.5, 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('delay_damages_deduction handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('delay_damages_deduction')
    from app.actions import client_reviewer_signoff
    try:
        out = client_reviewer_signoff.handle({'certificate_reference': 'sample', 'client_reviewer': 'sample', 'signoff_decision': 'pending', 'response_note': 'sample', 'routed_at': 'sample', 'responded_at': 'sample', 'channel': 'sample', 'signoff_action': 'route', 'response_state': 'sample', 'delivery_status': 'sample', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('client_reviewer_signoff handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('client_reviewer_signoff')
    from app.actions import role_based_permissions
    try:
        out = role_based_permissions.handle({'member_name': 'sample', 'member_role': 'contracts_manager', 'resource': 'sample', 'requested_permission': 'raise', 'allowed': True, 'permission_action': 'check', 'role_known': True, 'decision': 'sample', 'permissions': 'sample', 'permission_matrix': 'sample', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('role_based_permissions handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('role_based_permissions')
    from app.actions import contract_document_grounding
    try:
        out = contract_document_grounding.handle({'document_id': 'sample', 'document_type': 'conditions_of_contract', 'filename': 'sample', 'source_text': 'sample', 'content_hash': 'sample', 'clause_reference': 'sample', 'clause_text': 'sample', 'answer': 'sample', 'extracted_clauses': 'sample', 'grounding_action': 'ingest', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contract_document_grounding handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contract_document_grounding')
    from app.actions import certificate_view_and_export
    try:
        out = certificate_view_and_export.handle({'certificate_reference': 'sample', 'export_format': 'json', 'include_retention': True, 'include_delay_damages': True, 'content_type': 'sample', 'export_content': 'sample', 'generated_at': 'sample', 'export_action': 'view', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('certificate_view_and_export handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('certificate_view_and_export')
    from app.actions import audit
    try:
        out = audit.handle({'event': 'sample', 'entity': 'sample', 'actor': 'sample', 'detail': 'sample', 'audit_action': 'log', 'entries': 'sample', 'entry_id': 'sample', 'ledger_count': 1, 'chain_verified': True, 'payload_hash': 'sample', 'chain_hash': 'sample', 'request_hash': 'sample', 'records_walked': 1, 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import billing
    try:
        out = billing.handle({'certificate_reference': 'sample', 'amount': 1.5, 'usage_units': 1, 'customer_reference': 'sample', 'billing_action': 'record_usage', 'quota_remaining': 1.5, 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('billing handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('billing')
    from app.actions import code
    try:
        out = code.handle({'snippet': 'sample', 'language': 'sample', 'code_action': 'analyze', 'analysis': 'sample', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import construction
    try:
        out = construction.handle({'document_text': 'sample', 'analysis_type': 'generic', 'findings': 'sample', 'quantities': 'sample', 'construction_action': 'analyze', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction')
    from app.actions import review
    try:
        out = review.handle({'certificate_reference': 'sample', 'reviewer': 'sample', 'rating': 1, 'review_text': 'sample', 'review_action': 'get_reviews', 'review_id': 'sample', 'submitted': True, 'reviews': 'sample', 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('review handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('review')
    from app.actions import team
    try:
        out = team.handle({'member_name': 'sample', 'member_role': 'contracts_manager', 'email': 'guest@example.com', 'team_name': 'sample', 'team_action': 'list_teams', 'team_id': 'sample', 'block_role': 'sample', 'target_member': 'sample', 'created': True, 'invited': True, 'updated': True, 'invitation_token': 'sample', 'member_count': 1, 'authority_label': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import interim_payment_certificates
    out = interim_payment_certificates.handle({'certificate_number': 'sample', 'contract_reference': 'sample', 'certificate_period': 'sample', 'valuation_date': 'sample', 'completion_date': 'sample', 'boq_lines': 'sample', 'measured_amount': 1.5, 'previously_certified_amount': 1.5, 'gross_amount': 1.5, 'retention_amount': 1.5, 'retention_balance': 1.5, 'delay_damages_amount': 1.5, 'vat_amount': 1.5, 'net_amount': 1.5, 'status': 'draft', 'status_trail': 'sample', 'certificate_action': 'raise', 'actor': 'sample', 'actor_role': 'contracts_manager', 'client_reviewer': 'sample', 'client_response': 'pending', 'signoff_status': 'sample', 'note': 'sample', 'retention_authority_label': 'sample', 'delay_damages_authority_label': 'sample', 'vat_authority_label': 'sample', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('interim_payment_certificates returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('interim_payment_certificates')
    elif out.get('ok') is False:
        failures.append('interim_payment_certificates rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('interim_payment_certificates')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('interim_payment_certificates reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('interim_payment_certificates')
    from app.actions import commercial_settings_control
    out = commercial_settings_control.handle({'contract_reference': 'sample', 'retention_percentage': 1.0, 'retention_cap': 1.5, 'retention_release_trigger': 'on_issue', 'retention_half_release_fraction': 1.5, 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'delay_damages_grace_days': 1, 'vat_enabled': True, 'vat_rate': 1.5, 'settings_action': 'set', 'configured': True, 'settings_source': 'sample', 'authority_label': 'sample', 'settings_fingerprint': 'sample', 'retention_release_policy': 'sample', 'retention_release_share': 1.5, 'vat_applicable': True})
    if not isinstance(out, dict):
        failures.append('commercial_settings_control returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('commercial_settings_control')
    elif out.get('ok') is False:
        failures.append('commercial_settings_control rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('commercial_settings_control')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('commercial_settings_control reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('commercial_settings_control')
    from app.actions import retention_ledger
    out = retention_ledger.handle({'contract_reference': 'sample', 'certificate_reference': 'sample', 'certified_amount': 1.5, 'retention_percentage': 1.0, 'retention_withheld': 1.5, 'retention_released': 1.5, 'retention_balance': 1.5, 'previous_balance': 1.5, 'retention_cap': 1.5, 'release_trigger': 'on_issue', 'cap_applied': True, 'ledger_action': 'calculate', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('retention_ledger returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('retention_ledger')
    elif out.get('ok') is False:
        failures.append('retention_ledger rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('retention_ledger')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('retention_ledger reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('retention_ledger')
    from app.actions import delay_damages_deduction
    out = delay_damages_deduction.handle({'contract_reference': 'sample', 'certificate_reference': 'sample', 'completion_date': 'sample', 'period_end_date': 'sample', 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'previously_deducted': 1.5, 'days_late': 1, 'deduction_amount': 1.5, 'cap_reached': True, 'traced_completion_date': 'sample', 'deduction_action': 'calculate', 'damages_due': 1.5, 'incremental_due': 1.5, 'cap_remaining': 1.5, 'cap_remaining_after': 1.5, 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('delay_damages_deduction returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('delay_damages_deduction')
    elif out.get('ok') is False:
        failures.append('delay_damages_deduction rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('delay_damages_deduction')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('delay_damages_deduction reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('delay_damages_deduction')
    from app.actions import client_reviewer_signoff
    out = client_reviewer_signoff.handle({'certificate_reference': 'sample', 'client_reviewer': 'sample', 'signoff_decision': 'pending', 'response_note': 'sample', 'routed_at': 'sample', 'responded_at': 'sample', 'channel': 'sample', 'signoff_action': 'route', 'response_state': 'sample', 'delivery_status': 'sample', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('client_reviewer_signoff returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('client_reviewer_signoff')
    elif out.get('ok') is False:
        failures.append('client_reviewer_signoff rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('client_reviewer_signoff')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('client_reviewer_signoff reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('client_reviewer_signoff')
    from app.actions import role_based_permissions
    out = role_based_permissions.handle({'member_name': 'sample', 'member_role': 'contracts_manager', 'resource': 'sample', 'requested_permission': 'raise', 'allowed': True, 'permission_action': 'check', 'role_known': True, 'decision': 'sample', 'permissions': 'sample', 'permission_matrix': 'sample', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('role_based_permissions returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('role_based_permissions')
    elif out.get('ok') is False:
        failures.append('role_based_permissions rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('role_based_permissions')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('role_based_permissions reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('role_based_permissions')
    from app.actions import contract_document_grounding
    out = contract_document_grounding.handle({'document_id': 'sample', 'document_type': 'conditions_of_contract', 'filename': 'sample', 'source_text': 'sample', 'content_hash': 'sample', 'clause_reference': 'sample', 'clause_text': 'sample', 'answer': 'sample', 'extracted_clauses': 'sample', 'grounding_action': 'ingest', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('contract_document_grounding returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contract_document_grounding')
    elif out.get('ok') is False:
        failures.append('contract_document_grounding rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contract_document_grounding')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contract_document_grounding reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contract_document_grounding')
    from app.actions import certificate_view_and_export
    out = certificate_view_and_export.handle({'certificate_reference': 'sample', 'export_format': 'json', 'include_retention': True, 'include_delay_damages': True, 'content_type': 'sample', 'export_content': 'sample', 'generated_at': 'sample', 'export_action': 'view', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('certificate_view_and_export returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('certificate_view_and_export')
    elif out.get('ok') is False:
        failures.append('certificate_view_and_export rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('certificate_view_and_export')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('certificate_view_and_export reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('certificate_view_and_export')
    from app.actions import audit
    out = audit.handle({'event': 'sample', 'entity': 'sample', 'actor': 'sample', 'detail': 'sample', 'audit_action': 'log', 'entries': 'sample', 'entry_id': 'sample', 'ledger_count': 1, 'chain_verified': True, 'payload_hash': 'sample', 'chain_hash': 'sample', 'request_hash': 'sample', 'records_walked': 1, 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    from app.actions import billing
    out = billing.handle({'certificate_reference': 'sample', 'amount': 1.5, 'usage_units': 1, 'customer_reference': 'sample', 'billing_action': 'record_usage', 'quota_remaining': 1.5, 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('billing returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('billing')
    elif out.get('ok') is False:
        failures.append('billing rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('billing')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('billing reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('billing')
    from app.actions import code
    out = code.handle({'snippet': 'sample', 'language': 'sample', 'code_action': 'analyze', 'analysis': 'sample', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('code returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('code')
    elif out.get('ok') is False:
        failures.append('code rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('code')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('code reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('code')
    from app.actions import construction
    out = construction.handle({'document_text': 'sample', 'analysis_type': 'generic', 'findings': 'sample', 'quantities': 'sample', 'construction_action': 'analyze', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('construction returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction')
    elif out.get('ok') is False:
        failures.append('construction rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction')
    from app.actions import review
    out = review.handle({'certificate_reference': 'sample', 'reviewer': 'sample', 'rating': 1, 'review_text': 'sample', 'review_action': 'get_reviews', 'review_id': 'sample', 'submitted': True, 'reviews': 'sample', 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('review returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('review')
    elif out.get('ok') is False:
        failures.append('review rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('review')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('review reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('review')
    from app.actions import team
    out = team.handle({'member_name': 'sample', 'member_role': 'contracts_manager', 'email': 'guest@example.com', 'team_name': 'sample', 'team_action': 'list_teams', 'team_id': 'sample', 'block_role': 'sample', 'target_member': 'sample', 'created': True, 'invited': True, 'updated': True, 'invitation_token': 'sample', 'member_count': 1, 'authority_label': 'sample'})
    if not isinstance(out, dict):
        failures.append('team returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('team')
    elif out.get('ok') is False:
        failures.append('team rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('team')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('team reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('team')
    assert not failures, "; ".join(failures)
