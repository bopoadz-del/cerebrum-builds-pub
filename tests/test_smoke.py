"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import contractor_profiles_service_menu_and_suburbs
    assert contractor_profiles_service_menu_and_suburbs.CAPABILITY_ID
    from app.actions import contractor_availability_and_schedule
    assert contractor_availability_and_schedule.CAPABILITY_ID
    from app.actions import customer_browse_and_book_by_suburb_and_availabil
    assert customer_browse_and_book_by_suburb_and_availabil.CAPABILITY_ID
    from app.actions import aud_escrow_and_payout_split
    assert aud_escrow_and_payout_split.CAPABILITY_ID
    from app.actions import contractor_onboarding_and_document_certification
    assert contractor_onboarding_and_document_certification.CAPABILITY_ID
    from app.actions import customer_non_release_blocking
    assert customer_non_release_blocking.CAPABILITY_ID
    from app.actions import dispute_cases_with_evidence_and_officer_decision
    assert dispute_cases_with_evidence_and_officer_decision.CAPABILITY_ID
    from app.actions import calendar_sync_and_sms_notifications
    assert calendar_sync_and_sms_notifications.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import construction
    assert construction.CAPABILITY_ID
    from app.actions import google_drive
    assert google_drive.CAPABILITY_ID
    from app.actions import insurance
    assert insurance.CAPABILITY_ID
    from app.actions import local_drive
    assert local_drive.CAPABILITY_ID
    from app.actions import storage
    assert storage.CAPABILITY_ID
    from app.actions import web
    assert web.CAPABILITY_ID
    from app.actions import webhook
    assert webhook.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'code', 'construction', 'dispatch_matching', 'email', 'google_drive', 'insurance', 'local_drive', 'notification', 'storage', 'task_listing', 'transaction_state_machine', 'vendor_catalog', 'web', 'webhook']:
        load_block(block_id)
    actions = {'audit': 'log', 'email': 'send', 'notification': 'send', 'storage': 'store'}
    for block_id in ['audit', 'code', 'construction', 'dispatch_matching', 'email', 'google_drive', 'insurance', 'local_drive', 'notification', 'storage', 'task_listing', 'transaction_state_machine', 'vendor_catalog', 'web', 'webhook']:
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
    from app.actions import contractor_profiles_service_menu_and_suburbs
    try:
        out = contractor_profiles_service_menu_and_suburbs.handle({'reference': 'sample', 'status': 'open', 'contractor_name': 'sample', 'contact_email': 'guest@example.com', 'city': 'Gold Coast', 'active_suburbs': 'sample', 'service_menu': 'sample', 'base_price': 'email', 'abn': 'sample', 'service_radius_km': 1.0})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contractor_profiles_service_menu_and_suburbs handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contractor_profiles_service_menu_and_suburbs')
    from app.actions import contractor_availability_and_schedule
    try:
        out = contractor_availability_and_schedule.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'weekday': 'Monday', 'start_time': '10:00:00', 'end_time': '10:00:00', 'capacity': 1.0, 'available': True})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contractor_availability_and_schedule handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contractor_availability_and_schedule')
    from app.actions import customer_browse_and_book_by_suburb_and_availabil
    try:
        out = customer_browse_and_book_by_suburb_and_availabil.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'suburb': 'sample', 'service': 'sample', 'booking_date': '2026-09-03', 'start_time': '10:00:00', 'budget_min': 1.5, 'budget_max': 1.5, 'confirmation_mode': 'pending_owner_decision'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('customer_browse_and_book_by_suburb_and_availabil handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('customer_browse_and_book_by_suburb_and_availabil')
    from app.actions import aud_escrow_and_payout_split
    try:
        out = aud_escrow_and_payout_split.handle({'reference': 'sample', 'status': 'open', 'job_id': 'sample', 'amount': 1.5, 'platform_fee': 1.5, 'contractor_payout': 1.5, 'customer_signoff': True, 'payout_released': True})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('aud_escrow_and_payout_split handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('aud_escrow_and_payout_split')
    from app.actions import contractor_onboarding_and_document_certification
    try:
        out = contractor_onboarding_and_document_certification.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'insurance_certificate', 'document_text': 'sample', 'document_hash': 'sample', 'approver': 'sample', 'decision': 'pending', 'certification_status': 'pending'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contractor_onboarding_and_document_certification handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contractor_onboarding_and_document_certification')
    from app.actions import customer_non_release_blocking
    try:
        out = customer_non_release_blocking.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'job_id': 'sample', 'release_refused': True, 'reason_code': 'not_stated', 'blocking_status': 'blocked', 'reason': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('customer_non_release_blocking handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('customer_non_release_blocking')
    from app.actions import dispute_cases_with_evidence_and_officer_decision
    try:
        out = dispute_cases_with_evidence_and_officer_decision.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'job_id': 'sample', 'case_summary': 'sample', 'photo_count': 1.0, 'attachment_count': 1.0, 'officer_decision': 'pending', 'officer_id': 'sample', 'decision_rationale': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('dispute_cases_with_evidence_and_officer_decision handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('dispute_cases_with_evidence_and_officer_decision')
    from app.actions import calendar_sync_and_sms_notifications
    try:
        out = calendar_sync_and_sms_notifications.handle({'reference': 'sample', 'status': 'open', 'event_type': 'booking_created', 'channel': 'calendar', 'recipient': 'sample', 'message': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('calendar_sync_and_sms_notifications handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('calendar_sync_and_sms_notifications')
    from app.actions import audit
    try:
        out = audit.handle({'reference': 'sample', 'status': 'open', 'event_name': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample', 'principal_id': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import code
    try:
        out = code.handle({'reference': 'sample', 'status': 'open', 'language': 'python', 'operation': 'analyze', 'source_code': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import construction
    try:
        out = construction.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'analysis_type': 'generic'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction')
    from app.actions import google_drive
    try:
        out = google_drive.handle({'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'query': 'sample', 'access_token': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('google_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('google_drive')
    from app.actions import insurance
    try:
        out = insurance.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'generic'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('insurance handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('insurance')
    from app.actions import local_drive
    try:
        out = local_drive.handle({'reference': 'sample', 'status': 'open', 'file_name': 'sample', 'content': 'sample', 'operation': 'list'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('local_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('local_drive')
    from app.actions import storage
    try:
        out = storage.handle({'reference': 'sample', 'status': 'open', 'filename': 'sample', 'content': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('storage handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('storage')
    from app.actions import web
    try:
        out = web.handle({'reference': 'sample', 'status': 'open', 'url': 'sample', 'operation': 'extract_links', 'provider': 'mock'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('web handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('web')
    from app.actions import webhook
    try:
        out = webhook.handle({'reference': 'sample', 'status': 'open', 'endpoint_name': 'sample', 'target_url': 'sample', 'event_type': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('webhook handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('webhook')
    from app.actions import email
    try:
        out = email.handle({'reference': 'sample', 'status': 'open', 'operation': 'validate_address', 'recipient': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import contractor_profiles_service_menu_and_suburbs
    out = contractor_profiles_service_menu_and_suburbs.handle({'reference': 'sample', 'status': 'open', 'contractor_name': 'sample', 'contact_email': 'guest@example.com', 'city': 'Gold Coast', 'active_suburbs': 'sample', 'service_menu': 'sample', 'base_price': 'email', 'abn': 'sample', 'service_radius_km': 1.0})
    if not isinstance(out, dict):
        failures.append('contractor_profiles_service_menu_and_suburbs returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contractor_profiles_service_menu_and_suburbs')
    elif out.get('ok') is False:
        failures.append('contractor_profiles_service_menu_and_suburbs rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contractor_profiles_service_menu_and_suburbs')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contractor_profiles_service_menu_and_suburbs reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contractor_profiles_service_menu_and_suburbs')
    from app.actions import contractor_availability_and_schedule
    out = contractor_availability_and_schedule.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'weekday': 'Monday', 'start_time': '10:00:00', 'end_time': '10:00:00', 'capacity': 1.0, 'available': True})
    if not isinstance(out, dict):
        failures.append('contractor_availability_and_schedule returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contractor_availability_and_schedule')
    elif out.get('ok') is False:
        failures.append('contractor_availability_and_schedule rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contractor_availability_and_schedule')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contractor_availability_and_schedule reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contractor_availability_and_schedule')
    from app.actions import customer_browse_and_book_by_suburb_and_availabil
    out = customer_browse_and_book_by_suburb_and_availabil.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'suburb': 'sample', 'service': 'sample', 'booking_date': '2026-09-03', 'start_time': '10:00:00', 'budget_min': 1.5, 'budget_max': 1.5, 'confirmation_mode': 'pending_owner_decision'})
    if not isinstance(out, dict):
        failures.append('customer_browse_and_book_by_suburb_and_availabil returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('customer_browse_and_book_by_suburb_and_availabil')
    elif out.get('ok') is False:
        failures.append('customer_browse_and_book_by_suburb_and_availabil rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('customer_browse_and_book_by_suburb_and_availabil')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('customer_browse_and_book_by_suburb_and_availabil reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('customer_browse_and_book_by_suburb_and_availabil')
    from app.actions import aud_escrow_and_payout_split
    out = aud_escrow_and_payout_split.handle({'reference': 'sample', 'status': 'open', 'job_id': 'sample', 'amount': 1.5, 'platform_fee': 1.5, 'contractor_payout': 1.5, 'customer_signoff': True, 'payout_released': True})
    if not isinstance(out, dict):
        failures.append('aud_escrow_and_payout_split returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('aud_escrow_and_payout_split')
    elif out.get('ok') is False:
        failures.append('aud_escrow_and_payout_split rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('aud_escrow_and_payout_split')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('aud_escrow_and_payout_split reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('aud_escrow_and_payout_split')
    from app.actions import contractor_onboarding_and_document_certification
    out = contractor_onboarding_and_document_certification.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'insurance_certificate', 'document_text': 'sample', 'document_hash': 'sample', 'approver': 'sample', 'decision': 'pending', 'certification_status': 'pending'})
    if not isinstance(out, dict):
        failures.append('contractor_onboarding_and_document_certification returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contractor_onboarding_and_document_certification')
    elif out.get('ok') is False:
        failures.append('contractor_onboarding_and_document_certification rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contractor_onboarding_and_document_certification')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contractor_onboarding_and_document_certification reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contractor_onboarding_and_document_certification')
    from app.actions import customer_non_release_blocking
    out = customer_non_release_blocking.handle({'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'job_id': 'sample', 'release_refused': True, 'reason_code': 'not_stated', 'blocking_status': 'blocked', 'reason': 'sample'})
    if not isinstance(out, dict):
        failures.append('customer_non_release_blocking returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('customer_non_release_blocking')
    elif out.get('ok') is False:
        failures.append('customer_non_release_blocking rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('customer_non_release_blocking')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('customer_non_release_blocking reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('customer_non_release_blocking')
    from app.actions import dispute_cases_with_evidence_and_officer_decision
    out = dispute_cases_with_evidence_and_officer_decision.handle({'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'job_id': 'sample', 'case_summary': 'sample', 'photo_count': 1.0, 'attachment_count': 1.0, 'officer_decision': 'pending', 'officer_id': 'sample', 'decision_rationale': 'sample'})
    if not isinstance(out, dict):
        failures.append('dispute_cases_with_evidence_and_officer_decision returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('dispute_cases_with_evidence_and_officer_decision')
    elif out.get('ok') is False:
        failures.append('dispute_cases_with_evidence_and_officer_decision rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('dispute_cases_with_evidence_and_officer_decision')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('dispute_cases_with_evidence_and_officer_decision reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('dispute_cases_with_evidence_and_officer_decision')
    from app.actions import calendar_sync_and_sms_notifications
    out = calendar_sync_and_sms_notifications.handle({'reference': 'sample', 'status': 'open', 'event_type': 'booking_created', 'channel': 'calendar', 'recipient': 'sample', 'message': 'sample'})
    if not isinstance(out, dict):
        failures.append('calendar_sync_and_sms_notifications returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('calendar_sync_and_sms_notifications')
    elif out.get('ok') is False:
        failures.append('calendar_sync_and_sms_notifications rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('calendar_sync_and_sms_notifications')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('calendar_sync_and_sms_notifications reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('calendar_sync_and_sms_notifications')
    from app.actions import audit
    out = audit.handle({'reference': 'sample', 'status': 'open', 'event_name': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample', 'principal_id': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    from app.actions import code
    out = code.handle({'reference': 'sample', 'status': 'open', 'language': 'python', 'operation': 'analyze', 'source_code': 'sample'})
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
    out = construction.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'analysis_type': 'generic'})
    if not isinstance(out, dict):
        failures.append('construction returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction')
    elif out.get('ok') is False:
        failures.append('construction rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction')
    from app.actions import google_drive
    out = google_drive.handle({'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'query': 'sample', 'access_token': 'sample'})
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
    out = insurance.handle({'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'generic'})
    if not isinstance(out, dict):
        failures.append('insurance returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('insurance')
    elif out.get('ok') is False:
        failures.append('insurance rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('insurance')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('insurance reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('insurance')
    from app.actions import local_drive
    out = local_drive.handle({'reference': 'sample', 'status': 'open', 'file_name': 'sample', 'content': 'sample', 'operation': 'list'})
    if not isinstance(out, dict):
        failures.append('local_drive returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('local_drive')
    elif out.get('ok') is False:
        failures.append('local_drive rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('local_drive')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('local_drive reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('local_drive')
    from app.actions import storage
    out = storage.handle({'reference': 'sample', 'status': 'open', 'filename': 'sample', 'content': 'sample'})
    if not isinstance(out, dict):
        failures.append('storage returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('storage')
    elif out.get('ok') is False:
        failures.append('storage rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('storage')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('storage reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('storage')
    from app.actions import web
    out = web.handle({'reference': 'sample', 'status': 'open', 'url': 'sample', 'operation': 'extract_links', 'provider': 'mock'})
    if not isinstance(out, dict):
        failures.append('web returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('web')
    elif out.get('ok') is False:
        failures.append('web rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('web')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('web reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('web')
    from app.actions import webhook
    out = webhook.handle({'reference': 'sample', 'status': 'open', 'endpoint_name': 'sample', 'target_url': 'sample', 'event_type': 'sample'})
    if not isinstance(out, dict):
        failures.append('webhook returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('webhook')
    elif out.get('ok') is False:
        failures.append('webhook rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('webhook')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('webhook reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('webhook')
    from app.actions import email
    out = email.handle({'reference': 'sample', 'status': 'open', 'operation': 'validate_address', 'recipient': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    if not isinstance(out, dict):
        failures.append('email returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('email')
    elif out.get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('email')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('email reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('email')
    assert not failures, "; ".join(failures)
