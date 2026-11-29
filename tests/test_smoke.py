"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import subcontractor_profiles_and_service_menu
    assert subcontractor_profiles_and_service_menu.CAPABILITY_ID
    from app.actions import suburb_coverage_and_availability
    assert suburb_coverage_and_availability.CAPABILITY_ID
    from app.actions import booking_search_and_lifecycle
    assert booking_search_and_lifecycle.CAPABILITY_ID
    from app.actions import escrow_payments_and_commission_split
    assert escrow_payments_and_commission_split.CAPABILITY_ID
    from app.actions import compliance_certification_and_audit
    assert compliance_certification_and_audit.CAPABILITY_ID
    from app.actions import disputes_cases_and_customer_blocking
    assert disputes_cases_and_customer_blocking.CAPABILITY_ID
    from app.actions import notifications_and_integrations
    assert notifications_and_integrations.CAPABILITY_ID
    from app.actions import admin_dashboard_and_roles
    assert admin_dashboard_and_roles.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import audit_chain
    assert audit_chain.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import config
    assert config.CAPABILITY_ID
    from app.actions import dashboard
    assert dashboard.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import google_drive
    assert google_drive.CAPABILITY_ID
    from app.actions import insurance
    assert insurance.CAPABILITY_ID
    from app.actions import payment_escrow
    assert payment_escrow.CAPABILITY_ID
    from app.actions import review
    assert review.CAPABILITY_ID
    from app.actions import search
    assert search.CAPABILITY_ID
    from app.actions import version
    assert version.CAPABILITY_ID
    from app.actions import local_drive
    assert local_drive.CAPABILITY_ID
    from app.actions import webhook
    assert webhook.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'audit_chain', 'code', 'config', 'dashboard', 'dispatch_matching', 'email', 'google_drive', 'insurance', 'local_drive', 'notification', 'payment_escrow', 'review', 'search', 'task_listing', 'transaction_state_machine', 'vendor_catalog', 'version', 'webhook']:
        load_block(block_id)
    actions = {'audit': 'log', 'config': 'get', 'dashboard': 'render', 'email': 'send', 'notification': 'send', 'review': 'approve', 'version': 'publish_version'}
    for block_id in ['audit', 'audit_chain', 'code', 'config', 'dashboard', 'dispatch_matching', 'email', 'google_drive', 'insurance', 'local_drive', 'notification', 'payment_escrow', 'review', 'search', 'task_listing', 'transaction_state_machine', 'vendor_catalog', 'version', 'webhook']:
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
    from app.actions import subcontractor_profiles_and_service_menu
    try:
        out = subcontractor_profiles_and_service_menu.handle({'reference': 'sample', 'status': 'open', 'business_name': 'sample', 'trade': 'sample', 'service_name': 'sample', 'service_description': 'sample', 'duration_minutes': 1.5, 'price_aud': 1.5, 'requirements': 'sample', 'active_suburbs': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('subcontractor_profiles_and_service_menu handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('subcontractor_profiles_and_service_menu')
    from app.actions import suburb_coverage_and_availability
    try:
        out = suburb_coverage_and_availability.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'suburbs': 'Southport', 'working_days': 'Mon,Tue,Wed,Thu,Fri', 'working_hours': '08:00-17:00', 'time_off': '2026-09-03', 'upcoming_jobs': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('suburb_coverage_and_availability handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('suburb_coverage_and_availability')
    from app.actions import booking_search_and_lifecycle
    try:
        out = booking_search_and_lifecycle.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'service_name': 'sample', 'suburb': 'sample', 'booking_date': '2026-09-03', 'slot': '10:00:00', 'state': 'sample', 'amount_aud': 1.5})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('booking_search_and_lifecycle handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('booking_search_and_lifecycle')
    from app.actions import escrow_payments_and_commission_split
    try:
        out = escrow_payments_and_commission_split.handle({'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'amount_aud': 1.5, 'platform_commission_aud': 1.5, 'contractor_payout_aud': 1.5, 'gst_treatment': 'inclusive', 'tax_aud': 1.5, 'ledger_action': 'hold'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('escrow_payments_and_commission_split handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('escrow_payments_and_commission_split')
    from app.actions import compliance_certification_and_audit
    try:
        out = compliance_certification_and_audit.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'certificate', 'document_version': 'sample', 'expires_on': '2026-09-03', 'ai_recommendation': 'approve', 'ai_reason': 'sample', 'decision': 'pending', 'decision_reason': 'sample', 'decided_by': 'sample', 'decided_at': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('compliance_certification_and_audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('compliance_certification_and_audit')
    from app.actions import disputes_cases_and_customer_blocking
    try:
        out = disputes_cases_and_customer_blocking.handle({'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'contractor_id': 'sample', 'customer_id': 'sample', 'description': 'sample', 'attachments': 'sample', 'ai_summary': 'sample', 'ai_recommendation': 'sample', 'officer_decision': 'pending', 'customer_blocked': True, 'block_reason': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('disputes_cases_and_customer_blocking handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('disputes_cases_and_customer_blocking')
    from app.actions import notifications_and_integrations
    try:
        out = notifications_and_integrations.handle({'reference': 'sample', 'status': 'open', 'event_type': 'sample', 'channel': 'email', 'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'calendar_sync': True, 'drive_document_id': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('notifications_and_integrations handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('notifications_and_integrations')
    from app.actions import admin_dashboard_and_roles
    try:
        out = admin_dashboard_and_roles.handle({'reference': 'sample', 'status': 'open', 'role': 'owner', 'actor': 'sample', 'bookings_total': 1, 'escrow_balance_aud': 1.5, 'pending_certifications': 1, 'open_cases': 1, 'blocked_customers': 1, 'expiring_documents': 1})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('admin_dashboard_and_roles handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('admin_dashboard_and_roles')
    from app.actions import audit
    try:
        out = audit.handle({'reference': 'sample', 'status': 'open', 'actor': 'sample', 'action': 'sample', 'entity': 'sample', 'entity_id': 'sample', 'details': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import audit_chain
    try:
        out = audit_chain.handle({'reference': 'sample', 'status': 'open', 'action_type': 'sample', 'principal_id': 'sample', 'payload': 'sample', 'previous_hash': 'sample', 'record_hash': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit_chain handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit_chain')
    from app.actions import code
    try:
        out = code.handle({'reference': 'sample', 'status': 'open', 'language': 'python', 'source': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import config
    try:
        out = config.handle({'reference': 'sample', 'status': 'open', 'block': 'sample', 'key': 'sample', 'value': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('config handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('config')
    from app.actions import dashboard
    try:
        out = dashboard.handle({'reference': 'sample', 'status': 'open', 'layout': 'sample', 'widgets': 'sample', 'metrics': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('dashboard handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('dashboard')
    from app.actions import email
    try:
        out = email.handle({'reference': 'sample', 'status': 'open', 'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    from app.actions import google_drive
    try:
        out = google_drive.handle({'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'file_name': 'sample', 'mime_type': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('google_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('google_drive')
    from app.actions import insurance
    try:
        out = insurance.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'sample', 'analysis': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('insurance handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('insurance')
    from app.actions import payment_escrow
    try:
        out = payment_escrow.handle({'reference': 'sample', 'status': 'open', 'payment_id': 'sample', 'booking_id': 'sample', 'amount_aud': 'email', 'currency': 'sample', 'operation': 'hold'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('payment_escrow handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('payment_escrow')
    from app.actions import review
    try:
        out = review.handle({'reference': 'sample', 'status': 'open', 'entity_id': 'sample', 'rating': 1, 'comment': 'sample', 'decision': 'approve'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('review handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('review')
    from app.actions import search
    try:
        out = search.handle({'reference': 'sample', 'status': 'open', 'query': 'sample', 'results': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('search handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('search')
    from app.actions import version
    try:
        out = version.handle({'reference': 'sample', 'status': 'open', 'version': 'sample', 'component': 'sample', 'changelog': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('version handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('version')
    from app.actions import local_drive
    try:
        out = local_drive.handle({'reference': 'sample', 'status': 'open', 'path': 'email', 'file_name': 'sample', 'content': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('local_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('local_drive')
    from app.actions import webhook
    try:
        out = webhook.handle({'reference': 'sample', 'status': 'open', 'url': 'email', 'event': 'sample', 'payload': 'sample', 'delivery_status': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('webhook handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('webhook')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import subcontractor_profiles_and_service_menu
    out = subcontractor_profiles_and_service_menu.handle({'reference': 'sample', 'status': 'open', 'business_name': 'sample', 'trade': 'sample', 'service_name': 'sample', 'service_description': 'sample', 'duration_minutes': 1.5, 'price_aud': 1.5, 'requirements': 'sample', 'active_suburbs': 'sample'})
    if not isinstance(out, dict):
        failures.append('subcontractor_profiles_and_service_menu returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('subcontractor_profiles_and_service_menu')
    elif out.get('ok') is False:
        failures.append('subcontractor_profiles_and_service_menu rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('subcontractor_profiles_and_service_menu')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('subcontractor_profiles_and_service_menu reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('subcontractor_profiles_and_service_menu')
    from app.actions import suburb_coverage_and_availability
    out = suburb_coverage_and_availability.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'suburbs': 'Southport', 'working_days': 'Mon,Tue,Wed,Thu,Fri', 'working_hours': '08:00-17:00', 'time_off': '2026-09-03', 'upcoming_jobs': 'sample'})
    if not isinstance(out, dict):
        failures.append('suburb_coverage_and_availability returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('suburb_coverage_and_availability')
    elif out.get('ok') is False:
        failures.append('suburb_coverage_and_availability rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('suburb_coverage_and_availability')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('suburb_coverage_and_availability reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('suburb_coverage_and_availability')
    from app.actions import booking_search_and_lifecycle
    out = booking_search_and_lifecycle.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'service_name': 'sample', 'suburb': 'sample', 'booking_date': '2026-09-03', 'slot': '10:00:00', 'state': 'sample', 'amount_aud': 1.5})
    if not isinstance(out, dict):
        failures.append('booking_search_and_lifecycle returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('booking_search_and_lifecycle')
    elif out.get('ok') is False:
        failures.append('booking_search_and_lifecycle rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('booking_search_and_lifecycle')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('booking_search_and_lifecycle reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('booking_search_and_lifecycle')
    from app.actions import escrow_payments_and_commission_split
    out = escrow_payments_and_commission_split.handle({'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'amount_aud': 1.5, 'platform_commission_aud': 1.5, 'contractor_payout_aud': 1.5, 'gst_treatment': 'inclusive', 'tax_aud': 1.5, 'ledger_action': 'hold'})
    if not isinstance(out, dict):
        failures.append('escrow_payments_and_commission_split returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('escrow_payments_and_commission_split')
    elif out.get('ok') is False:
        failures.append('escrow_payments_and_commission_split rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('escrow_payments_and_commission_split')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('escrow_payments_and_commission_split reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('escrow_payments_and_commission_split')
    from app.actions import compliance_certification_and_audit
    out = compliance_certification_and_audit.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'certificate', 'document_version': 'sample', 'expires_on': '2026-09-03', 'ai_recommendation': 'approve', 'ai_reason': 'sample', 'decision': 'pending', 'decision_reason': 'sample', 'decided_by': 'sample', 'decided_at': 'sample'})
    if not isinstance(out, dict):
        failures.append('compliance_certification_and_audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('compliance_certification_and_audit')
    elif out.get('ok') is False:
        failures.append('compliance_certification_and_audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('compliance_certification_and_audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('compliance_certification_and_audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('compliance_certification_and_audit')
    from app.actions import disputes_cases_and_customer_blocking
    out = disputes_cases_and_customer_blocking.handle({'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'contractor_id': 'sample', 'customer_id': 'sample', 'description': 'sample', 'attachments': 'sample', 'ai_summary': 'sample', 'ai_recommendation': 'sample', 'officer_decision': 'pending', 'customer_blocked': True, 'block_reason': 'sample'})
    if not isinstance(out, dict):
        failures.append('disputes_cases_and_customer_blocking returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('disputes_cases_and_customer_blocking')
    elif out.get('ok') is False:
        failures.append('disputes_cases_and_customer_blocking rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('disputes_cases_and_customer_blocking')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('disputes_cases_and_customer_blocking reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('disputes_cases_and_customer_blocking')
    from app.actions import notifications_and_integrations
    out = notifications_and_integrations.handle({'reference': 'sample', 'status': 'open', 'event_type': 'sample', 'channel': 'email', 'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'calendar_sync': True, 'drive_document_id': 'sample'})
    if not isinstance(out, dict):
        failures.append('notifications_and_integrations returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('notifications_and_integrations')
    elif out.get('ok') is False:
        failures.append('notifications_and_integrations rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('notifications_and_integrations')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('notifications_and_integrations reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('notifications_and_integrations')
    from app.actions import admin_dashboard_and_roles
    out = admin_dashboard_and_roles.handle({'reference': 'sample', 'status': 'open', 'role': 'owner', 'actor': 'sample', 'bookings_total': 1, 'escrow_balance_aud': 1.5, 'pending_certifications': 1, 'open_cases': 1, 'blocked_customers': 1, 'expiring_documents': 1})
    if not isinstance(out, dict):
        failures.append('admin_dashboard_and_roles returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('admin_dashboard_and_roles')
    elif out.get('ok') is False:
        failures.append('admin_dashboard_and_roles rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('admin_dashboard_and_roles')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('admin_dashboard_and_roles reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('admin_dashboard_and_roles')
    from app.actions import audit
    out = audit.handle({'reference': 'sample', 'status': 'open', 'actor': 'sample', 'action': 'sample', 'entity': 'sample', 'entity_id': 'sample', 'details': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    from app.actions import audit_chain
    out = audit_chain.handle({'reference': 'sample', 'status': 'open', 'action_type': 'sample', 'principal_id': 'sample', 'payload': 'sample', 'previous_hash': 'sample', 'record_hash': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit_chain returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit_chain')
    elif out.get('ok') is False:
        failures.append('audit_chain rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit_chain')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit_chain reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit_chain')
    from app.actions import code
    out = code.handle({'reference': 'sample', 'status': 'open', 'language': 'python', 'source': 'sample'})
    if not isinstance(out, dict):
        failures.append('code returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('code')
    elif out.get('ok') is False:
        failures.append('code rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('code')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('code reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('code')
    from app.actions import config
    out = config.handle({'reference': 'sample', 'status': 'open', 'block': 'sample', 'key': 'sample', 'value': 'sample'})
    if not isinstance(out, dict):
        failures.append('config returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('config')
    elif out.get('ok') is False:
        failures.append('config rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('config')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('config reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('config')
    from app.actions import dashboard
    out = dashboard.handle({'reference': 'sample', 'status': 'open', 'layout': 'sample', 'widgets': 'sample', 'metrics': 'sample'})
    if not isinstance(out, dict):
        failures.append('dashboard returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('dashboard')
    elif out.get('ok') is False:
        failures.append('dashboard rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('dashboard')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('dashboard reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('dashboard')
    from app.actions import email
    out = email.handle({'reference': 'sample', 'status': 'open', 'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    if not isinstance(out, dict):
        failures.append('email returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('email')
    elif out.get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('email')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('email reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('email')
    from app.actions import google_drive
    out = google_drive.handle({'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'file_name': 'sample', 'mime_type': 'sample'})
    if not isinstance(out, dict):
        failures.append('google_drive returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('google_drive')
    elif out.get('ok') is False:
        failures.append('google_drive rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('google_drive')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('google_drive reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('google_drive')
    from app.actions import insurance
    out = insurance.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'sample', 'analysis': 'sample'})
    if not isinstance(out, dict):
        failures.append('insurance returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('insurance')
    elif out.get('ok') is False:
        failures.append('insurance rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('insurance')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('insurance reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('insurance')
    from app.actions import payment_escrow
    out = payment_escrow.handle({'reference': 'sample', 'status': 'open', 'payment_id': 'sample', 'booking_id': 'sample', 'amount_aud': 'email', 'currency': 'sample', 'operation': 'hold'})
    if not isinstance(out, dict):
        failures.append('payment_escrow returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('payment_escrow')
    elif out.get('ok') is False:
        failures.append('payment_escrow rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('payment_escrow')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('payment_escrow reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('payment_escrow')
    from app.actions import review
    out = review.handle({'reference': 'sample', 'status': 'open', 'entity_id': 'sample', 'rating': 1, 'comment': 'sample', 'decision': 'approve'})
    if not isinstance(out, dict):
        failures.append('review returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('review')
    elif out.get('ok') is False:
        failures.append('review rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('review')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('review reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('review')
    from app.actions import search
    out = search.handle({'reference': 'sample', 'status': 'open', 'query': 'sample', 'results': 'sample'})
    if not isinstance(out, dict):
        failures.append('search returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('search')
    elif out.get('ok') is False:
        failures.append('search rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('search')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('search reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('search')
    from app.actions import version
    out = version.handle({'reference': 'sample', 'status': 'open', 'version': 'sample', 'component': 'sample', 'changelog': 'sample'})
    if not isinstance(out, dict):
        failures.append('version returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('version')
    elif out.get('ok') is False:
        failures.append('version rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('version')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('version reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('version')
    from app.actions import local_drive
    out = local_drive.handle({'reference': 'sample', 'status': 'open', 'path': 'email', 'file_name': 'sample', 'content': 'sample'})
    if not isinstance(out, dict):
        failures.append('local_drive returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('local_drive')
    elif out.get('ok') is False:
        failures.append('local_drive rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('local_drive')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('local_drive reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('local_drive')
    from app.actions import webhook
    out = webhook.handle({'reference': 'sample', 'status': 'open', 'url': 'email', 'event': 'sample', 'payload': 'sample', 'delivery_status': 'sample'})
    if not isinstance(out, dict):
        failures.append('webhook returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('webhook')
    elif out.get('ok') is False:
        failures.append('webhook rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('webhook')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('webhook reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('webhook')
    assert not failures, "; ".join(failures)
