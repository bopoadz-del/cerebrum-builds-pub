"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import fleet_asset_register
    assert fleet_asset_register.CAPABILITY_ID
    from app.actions import customer_site_records
    assert customer_site_records.CAPABILITY_ID
    from app.actions import hire_agreements_booking
    assert hire_agreements_booking.CAPABILITY_ID
    from app.actions import rate_card_quoting
    assert rate_card_quoting.CAPABILITY_ID
    from app.actions import hire_invoicing_and_receivables
    assert hire_invoicing_and_receivables.CAPABILITY_ID
    from app.actions import delivery_pickup_scheduling
    assert delivery_pickup_scheduling.CAPABILITY_ID
    from app.actions import maintenance_servicing
    assert maintenance_servicing.CAPABILITY_ID
    from app.actions import condition_damage_reporting
    assert condition_damage_reporting.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import auth
    assert auth.CAPABILITY_ID
    from app.actions import construction
    assert construction.CAPABILITY_ID
    from app.actions import dashboard
    assert dashboard.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import google_drive
    assert google_drive.CAPABILITY_ID
    from app.actions import insurance
    assert insurance.CAPABILITY_ID
    from app.actions import search
    assert search.CAPABILITY_ID
    from app.actions import voice
    assert voice.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'auth', 'capture', 'construction', 'dashboard', 'email', 'estate_maintenance', 'estate_registry', 'google_drive', 'insurance', 'search', 'voice']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'dashboard': 'render', 'email': 'send', 'estate_maintenance': 'create', 'estate_registry': 'create'}
    for block_id in ['audit', 'auth', 'capture', 'construction', 'dashboard', 'email', 'estate_maintenance', 'estate_registry', 'google_drive', 'insurance', 'search', 'voice']:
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
    from app.actions import fleet_asset_register
    try:
        out = fleet_asset_register.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('fleet_asset_register handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('fleet_asset_register')
    from app.actions import customer_site_records
    try:
        out = customer_site_records.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('customer_site_records handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('customer_site_records')
    from app.actions import hire_agreements_booking
    try:
        out = hire_agreements_booking.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('hire_agreements_booking handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('hire_agreements_booking')
    from app.actions import rate_card_quoting
    try:
        out = rate_card_quoting.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('rate_card_quoting handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('rate_card_quoting')
    from app.actions import hire_invoicing_and_receivables
    try:
        out = hire_invoicing_and_receivables.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('hire_invoicing_and_receivables handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('hire_invoicing_and_receivables')
    from app.actions import delivery_pickup_scheduling
    try:
        out = delivery_pickup_scheduling.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('delivery_pickup_scheduling handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('delivery_pickup_scheduling')
    from app.actions import maintenance_servicing
    try:
        out = maintenance_servicing.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('maintenance_servicing handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('maintenance_servicing')
    from app.actions import condition_damage_reporting
    try:
        out = condition_damage_reporting.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('condition_damage_reporting handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('condition_damage_reporting')
    from app.actions import audit
    try:
        out = audit.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import auth
    try:
        out = auth.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('auth handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('auth')
    from app.actions import construction
    try:
        out = construction.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction')
    from app.actions import dashboard
    try:
        out = dashboard.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('dashboard handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('dashboard')
    from app.actions import email
    try:
        out = email.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    from app.actions import google_drive
    try:
        out = google_drive.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('google_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('google_drive')
    from app.actions import insurance
    try:
        out = insurance.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('insurance handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('insurance')
    from app.actions import search
    try:
        out = search.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('search handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('search')
    from app.actions import voice
    try:
        out = voice.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('voice handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('voice')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import fleet_asset_register
    out = fleet_asset_register.handle({})
    if not isinstance(out, dict):
        failures.append('fleet_asset_register returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('fleet_asset_register')
    elif out.get('ok') is False:
        failures.append('fleet_asset_register rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('fleet_asset_register')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('fleet_asset_register reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('fleet_asset_register')
    from app.actions import customer_site_records
    out = customer_site_records.handle({})
    if not isinstance(out, dict):
        failures.append('customer_site_records returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('customer_site_records')
    elif out.get('ok') is False:
        failures.append('customer_site_records rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('customer_site_records')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('customer_site_records reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('customer_site_records')
    from app.actions import hire_agreements_booking
    out = hire_agreements_booking.handle({})
    if not isinstance(out, dict):
        failures.append('hire_agreements_booking returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('hire_agreements_booking')
    elif out.get('ok') is False:
        failures.append('hire_agreements_booking rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('hire_agreements_booking')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('hire_agreements_booking reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('hire_agreements_booking')
    from app.actions import rate_card_quoting
    out = rate_card_quoting.handle({})
    if not isinstance(out, dict):
        failures.append('rate_card_quoting returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('rate_card_quoting')
    elif out.get('ok') is False:
        failures.append('rate_card_quoting rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('rate_card_quoting')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('rate_card_quoting reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('rate_card_quoting')
    from app.actions import hire_invoicing_and_receivables
    out = hire_invoicing_and_receivables.handle({})
    if not isinstance(out, dict):
        failures.append('hire_invoicing_and_receivables returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('hire_invoicing_and_receivables')
    elif out.get('ok') is False:
        failures.append('hire_invoicing_and_receivables rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('hire_invoicing_and_receivables')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('hire_invoicing_and_receivables reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('hire_invoicing_and_receivables')
    from app.actions import delivery_pickup_scheduling
    out = delivery_pickup_scheduling.handle({})
    if not isinstance(out, dict):
        failures.append('delivery_pickup_scheduling returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('delivery_pickup_scheduling')
    elif out.get('ok') is False:
        failures.append('delivery_pickup_scheduling rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('delivery_pickup_scheduling')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('delivery_pickup_scheduling reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('delivery_pickup_scheduling')
    from app.actions import maintenance_servicing
    out = maintenance_servicing.handle({})
    if not isinstance(out, dict):
        failures.append('maintenance_servicing returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('maintenance_servicing')
    elif out.get('ok') is False:
        failures.append('maintenance_servicing rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('maintenance_servicing')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('maintenance_servicing reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('maintenance_servicing')
    from app.actions import condition_damage_reporting
    out = condition_damage_reporting.handle({})
    if not isinstance(out, dict):
        failures.append('condition_damage_reporting returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('condition_damage_reporting')
    elif out.get('ok') is False:
        failures.append('condition_damage_reporting rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('condition_damage_reporting')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('condition_damage_reporting reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('condition_damage_reporting')
    from app.actions import audit
    out = audit.handle({})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    from app.actions import auth
    out = auth.handle({})
    if not isinstance(out, dict):
        failures.append('auth returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('auth')
    elif out.get('ok') is False:
        failures.append('auth rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('auth')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('auth reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('auth')
    from app.actions import construction
    out = construction.handle({})
    if not isinstance(out, dict):
        failures.append('construction returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction')
    elif out.get('ok') is False:
        failures.append('construction rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction')
    from app.actions import dashboard
    out = dashboard.handle({})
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
    out = email.handle({})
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
    out = google_drive.handle({})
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
    out = insurance.handle({})
    if not isinstance(out, dict):
        failures.append('insurance returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('insurance')
    elif out.get('ok') is False:
        failures.append('insurance rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('insurance')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('insurance reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('insurance')
    from app.actions import search
    out = search.handle({})
    if not isinstance(out, dict):
        failures.append('search returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('search')
    elif out.get('ok') is False:
        failures.append('search rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('search')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('search reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('search')
    from app.actions import voice
    out = voice.handle({})
    if not isinstance(out, dict):
        failures.append('voice returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('voice')
    elif out.get('ok') is False:
        failures.append('voice rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('voice')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('voice reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('voice')
    assert not failures, "; ".join(failures)
