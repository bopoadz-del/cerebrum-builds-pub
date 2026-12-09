"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import customer_records
    assert customer_records.CAPABILITY_ID
    from app.actions import booking_management
    assert booking_management.CAPABILITY_ID
    from app.actions import contractor_roster
    assert contractor_roster.CAPABILITY_ID
    from app.actions import office_dispatch_view
    assert office_dispatch_view.CAPABILITY_ID
    from app.actions import quotes_and_invoices
    assert quotes_and_invoices.CAPABILITY_ID
    from app.actions import contractor_field_view
    assert contractor_field_view.CAPABILITY_ID
    from app.actions import claim_pool_mode_optional
    assert claim_pool_mode_optional.CAPABILITY_ID
    from app.actions import document_upload_and_price_list
    assert document_upload_and_price_list.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import capture
    assert capture.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import config
    assert config.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import team
    assert team.CAPABILITY_ID
    from app.actions import voice
    assert voice.CAPABILITY_ID
    from app.actions import notification
    assert notification.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'auth', 'capture', 'code', 'config', 'database', 'dispatch_matching', 'email', 'notification', 'offer_bidding', 'team', 'transaction_state_machine', 'vendor_catalog', 'voice']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'config': 'get', 'database': 'query', 'email': 'send', 'notification': 'send', 'team': 'create_team'}
    for block_id in ['audit', 'auth', 'capture', 'code', 'config', 'database', 'dispatch_matching', 'email', 'notification', 'offer_bidding', 'team', 'transaction_state_machine', 'vendor_catalog', 'voice']:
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
    from app.actions import customer_records
    try:
        out = customer_records.handle({'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_address': 'sample', 'notes': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('customer_records handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('customer_records')
    from app.actions import booking_management
    try:
        out = booking_management.handle({'customer_id': 'sample', 'contractor_id': 'sample', 'service': 'sample', 'property_type': 'sample', 'rooms': 1, 'requested_at': '2026-09-03T10:00:00', 'price': 1.5, 'status': 'enquiry', 'notes': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('booking_management handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('booking_management')
    from app.actions import contractor_roster
    try:
        out = contractor_roster.handle({'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_area': 'sample', 'capacity': 1, 'active': True, 'specialties': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contractor_roster handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contractor_roster')
    from app.actions import office_dispatch_view
    try:
        out = office_dispatch_view.handle({'booking_id': 'sample', 'contractor_id': 'sample', 'requested_at': 'sample', 'suburb': 'sample', 'status': 'incoming', 'job_id': 'sample', 'required_skill': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('office_dispatch_view handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('office_dispatch_view')
    from app.actions import quotes_and_invoices
    try:
        out = quotes_and_invoices.handle({'booking_id': 'sample', 'customer_id': 'sample', 'service': 'sample', 'rooms': 1, 'price': 1.5, 'tax_treatment': 'exclusive', 'tax_amount': 1.5, 'total': 1.5, 'deposit': 1.5, 'document_type': 'quote', 'currency': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('quotes_and_invoices handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('quotes_and_invoices')
    from app.actions import contractor_field_view
    try:
        out = contractor_field_view.handle({'contractor_id': 'sample', 'booking_id': 'sample', 'service_address': 'sample', 'contact_phone': 'sample', 'requested_at': 'sample', 'status': 'enquiry'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contractor_field_view handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contractor_field_view')
    from app.actions import claim_pool_mode_optional
    try:
        out = claim_pool_mode_optional.handle({'booking_id': 'sample', 'contractor_id': 'sample', 'offer_amount': 1.5, 'mode': 'office_assign', 'status': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('claim_pool_mode_optional handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('claim_pool_mode_optional')
    from app.actions import document_upload_and_price_list
    try:
        out = document_upload_and_price_list.handle({'filename': 'sample', 'content_type': 'sample', 'content': 'sample', 'question': 'sample', 'document_id': 'sample', 'chunk_count': 1.0})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('document_upload_and_price_list handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('document_upload_and_price_list')
    from app.actions import audit
    try:
        out = audit.handle({'actor': 'sample', 'event': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import capture
    try:
        out = capture.handle({'raw_text': 'sample', 'source': 'sample', 'tags': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('capture handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('capture')
    from app.actions import code
    try:
        out = code.handle({'code': 'sample', 'language': 'sample', 'operation': 'sample', 'purpose': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import config
    try:
        out = config.handle({'key': 'sample', 'value': 'email', 'namespace': 'platform'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('config handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('config')
    from app.actions import email
    try:
        out = email.handle({'to_address': 'guest@example.com', 'subject': 'sample', 'body': 'sample', 'template': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    from app.actions import team
    try:
        out = team.handle({'user_id': 'sample', 'name': 'sample', 'slug': 'sample', 'plan': 'sample', 'role': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team')
    from app.actions import voice
    try:
        out = voice.handle({'text': 'sample', 'language': 'sample', 'operation': 'sample', 'provider': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('voice handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('voice')
    from app.actions import notification
    try:
        out = notification.handle({'recipient': 'sample', 'topic': 'sample', 'message': 'sample', 'channel': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('notification handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('notification')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import customer_records
    out = customer_records.handle({'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_address': 'sample', 'notes': 'sample'})
    if not isinstance(out, dict):
        failures.append('customer_records returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('customer_records')
    elif out.get('ok') is False:
        failures.append('customer_records rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('customer_records')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('customer_records reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('customer_records')
    from app.actions import booking_management
    out = booking_management.handle({'customer_id': 'sample', 'contractor_id': 'sample', 'service': 'sample', 'property_type': 'sample', 'rooms': 1, 'requested_at': '2026-09-03T10:00:00', 'price': 1.5, 'status': 'enquiry', 'notes': 'sample'})
    if not isinstance(out, dict):
        failures.append('booking_management returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('booking_management')
    elif out.get('ok') is False:
        failures.append('booking_management rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('booking_management')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('booking_management reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('booking_management')
    from app.actions import contractor_roster
    out = contractor_roster.handle({'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_area': 'sample', 'capacity': 1, 'active': True, 'specialties': 'sample'})
    if not isinstance(out, dict):
        failures.append('contractor_roster returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contractor_roster')
    elif out.get('ok') is False:
        failures.append('contractor_roster rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contractor_roster')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contractor_roster reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contractor_roster')
    from app.actions import office_dispatch_view
    out = office_dispatch_view.handle({'booking_id': 'sample', 'contractor_id': 'sample', 'requested_at': 'sample', 'suburb': 'sample', 'status': 'incoming', 'job_id': 'sample', 'required_skill': 'sample'})
    if not isinstance(out, dict):
        failures.append('office_dispatch_view returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('office_dispatch_view')
    elif out.get('ok') is False:
        failures.append('office_dispatch_view rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('office_dispatch_view')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('office_dispatch_view reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('office_dispatch_view')
    from app.actions import quotes_and_invoices
    out = quotes_and_invoices.handle({'booking_id': 'sample', 'customer_id': 'sample', 'service': 'sample', 'rooms': 1, 'price': 1.5, 'tax_treatment': 'exclusive', 'tax_amount': 1.5, 'total': 1.5, 'deposit': 1.5, 'document_type': 'quote', 'currency': 'sample'})
    if not isinstance(out, dict):
        failures.append('quotes_and_invoices returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('quotes_and_invoices')
    elif out.get('ok') is False:
        failures.append('quotes_and_invoices rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('quotes_and_invoices')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('quotes_and_invoices reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('quotes_and_invoices')
    from app.actions import contractor_field_view
    out = contractor_field_view.handle({'contractor_id': 'sample', 'booking_id': 'sample', 'service_address': 'sample', 'contact_phone': 'sample', 'requested_at': 'sample', 'status': 'enquiry'})
    if not isinstance(out, dict):
        failures.append('contractor_field_view returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contractor_field_view')
    elif out.get('ok') is False:
        failures.append('contractor_field_view rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contractor_field_view')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contractor_field_view reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contractor_field_view')
    from app.actions import claim_pool_mode_optional
    out = claim_pool_mode_optional.handle({'booking_id': 'sample', 'contractor_id': 'sample', 'offer_amount': 1.5, 'mode': 'office_assign', 'status': 'sample'})
    if not isinstance(out, dict):
        failures.append('claim_pool_mode_optional returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('claim_pool_mode_optional')
    elif out.get('ok') is False:
        failures.append('claim_pool_mode_optional rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('claim_pool_mode_optional')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('claim_pool_mode_optional reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('claim_pool_mode_optional')
    from app.actions import document_upload_and_price_list
    out = document_upload_and_price_list.handle({'filename': 'sample', 'content_type': 'sample', 'content': 'sample', 'question': 'sample', 'document_id': 'sample', 'chunk_count': 1.0})
    if not isinstance(out, dict):
        failures.append('document_upload_and_price_list returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('document_upload_and_price_list')
    elif out.get('ok') is False:
        failures.append('document_upload_and_price_list rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('document_upload_and_price_list')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('document_upload_and_price_list reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('document_upload_and_price_list')
    from app.actions import audit
    out = audit.handle({'actor': 'sample', 'event': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    from app.actions import capture
    out = capture.handle({'raw_text': 'sample', 'source': 'sample', 'tags': 'sample'})
    if not isinstance(out, dict):
        failures.append('capture returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('capture')
    elif out.get('ok') is False:
        failures.append('capture rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('capture')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('capture reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('capture')
    from app.actions import code
    out = code.handle({'code': 'sample', 'language': 'sample', 'operation': 'sample', 'purpose': 'sample'})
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
    out = config.handle({'key': 'sample', 'value': 'email', 'namespace': 'platform'})
    if not isinstance(out, dict):
        failures.append('config returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('config')
    elif out.get('ok') is False:
        failures.append('config rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('config')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('config reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('config')
    from app.actions import email
    out = email.handle({'to_address': 'guest@example.com', 'subject': 'sample', 'body': 'sample', 'template': 'sample'})
    if not isinstance(out, dict):
        failures.append('email returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('email')
    elif out.get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('email')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('email reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('email')
    from app.actions import team
    out = team.handle({'user_id': 'sample', 'name': 'sample', 'slug': 'sample', 'plan': 'sample', 'role': 'sample'})
    if not isinstance(out, dict):
        failures.append('team returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('team')
    elif out.get('ok') is False:
        failures.append('team rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('team')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('team reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('team')
    from app.actions import voice
    out = voice.handle({'text': 'sample', 'language': 'sample', 'operation': 'sample', 'provider': 'sample'})
    if not isinstance(out, dict):
        failures.append('voice returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('voice')
    elif out.get('ok') is False:
        failures.append('voice rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('voice')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('voice reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('voice')
    from app.actions import notification
    out = notification.handle({'recipient': 'sample', 'topic': 'sample', 'message': 'sample', 'channel': 'sample'})
    if not isinstance(out, dict):
        failures.append('notification returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('notification')
    elif out.get('ok') is False:
        failures.append('notification rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('notification')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('notification reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('notification')
    assert not failures, "; ".join(failures)
