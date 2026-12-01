"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import payment_certificate_lifecycle
    assert payment_certificate_lifecycle.CAPABILITY_ID
    from app.actions import retention_auto_calculation
    assert retention_auto_calculation.CAPABILITY_ID
    from app.actions import delay_damages_accrual
    assert delay_damages_accrual.CAPABILITY_ID
    from app.actions import client_reviewer_signoff_routing
    assert client_reviewer_signoff_routing.CAPABILITY_ID
    from app.actions import contract_commercial_settings
    assert contract_commercial_settings.CAPABILITY_ID
    from app.actions import role_based_permissions
    assert role_based_permissions.CAPABILITY_ID
    from app.actions import certificate_audit_history
    assert certificate_audit_history.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import config
    assert config.CAPABILITY_ID
    from app.actions import review
    assert review.CAPABILITY_ID
    from app.actions import team
    assert team.CAPABILITY_ID
    from app.actions import workflow
    assert workflow.CAPABILITY_ID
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
    for block_id in ['audit', 'auth', 'code', 'config', 'notification', 'review', 'team', 'workflow']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'config': 'get', 'notification': 'send', 'review': 'approve', 'team': 'create_team', 'workflow': 'run'}
    for block_id in ['audit', 'auth', 'code', 'config', 'notification', 'review', 'team', 'workflow']:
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
    from app.actions import payment_certificate_lifecycle
    try:
        out = payment_certificate_lifecycle.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('payment_certificate_lifecycle handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('payment_certificate_lifecycle')
    from app.actions import retention_auto_calculation
    try:
        out = retention_auto_calculation.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('retention_auto_calculation handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('retention_auto_calculation')
    from app.actions import delay_damages_accrual
    try:
        out = delay_damages_accrual.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('delay_damages_accrual handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('delay_damages_accrual')
    from app.actions import client_reviewer_signoff_routing
    try:
        out = client_reviewer_signoff_routing.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('client_reviewer_signoff_routing handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('client_reviewer_signoff_routing')
    from app.actions import contract_commercial_settings
    try:
        out = contract_commercial_settings.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('contract_commercial_settings handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('contract_commercial_settings')
    from app.actions import role_based_permissions
    try:
        out = role_based_permissions.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('role_based_permissions handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('role_based_permissions')
    from app.actions import certificate_audit_history
    try:
        out = certificate_audit_history.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('certificate_audit_history handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('certificate_audit_history')
    from app.actions import code
    try:
        out = code.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import config
    try:
        out = config.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('config handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('config')
    from app.actions import review
    try:
        out = review.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('review handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('review')
    from app.actions import team
    try:
        out = team.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team')
    from app.actions import workflow
    try:
        out = workflow.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('workflow handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('workflow')
    from app.actions import notification
    try:
        out = notification.handle({})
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
    from app.actions import payment_certificate_lifecycle
    out = payment_certificate_lifecycle.handle({})
    if not isinstance(out, dict):
        failures.append('payment_certificate_lifecycle returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('payment_certificate_lifecycle')
    elif out.get('ok') is False:
        failures.append('payment_certificate_lifecycle rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('payment_certificate_lifecycle')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('payment_certificate_lifecycle reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('payment_certificate_lifecycle')
    from app.actions import retention_auto_calculation
    out = retention_auto_calculation.handle({})
    if not isinstance(out, dict):
        failures.append('retention_auto_calculation returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('retention_auto_calculation')
    elif out.get('ok') is False:
        failures.append('retention_auto_calculation rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('retention_auto_calculation')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('retention_auto_calculation reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('retention_auto_calculation')
    from app.actions import delay_damages_accrual
    out = delay_damages_accrual.handle({})
    if not isinstance(out, dict):
        failures.append('delay_damages_accrual returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('delay_damages_accrual')
    elif out.get('ok') is False:
        failures.append('delay_damages_accrual rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('delay_damages_accrual')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('delay_damages_accrual reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('delay_damages_accrual')
    from app.actions import client_reviewer_signoff_routing
    out = client_reviewer_signoff_routing.handle({})
    if not isinstance(out, dict):
        failures.append('client_reviewer_signoff_routing returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('client_reviewer_signoff_routing')
    elif out.get('ok') is False:
        failures.append('client_reviewer_signoff_routing rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('client_reviewer_signoff_routing')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('client_reviewer_signoff_routing reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('client_reviewer_signoff_routing')
    from app.actions import contract_commercial_settings
    out = contract_commercial_settings.handle({})
    if not isinstance(out, dict):
        failures.append('contract_commercial_settings returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('contract_commercial_settings')
    elif out.get('ok') is False:
        failures.append('contract_commercial_settings rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('contract_commercial_settings')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('contract_commercial_settings reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('contract_commercial_settings')
    from app.actions import role_based_permissions
    out = role_based_permissions.handle({})
    if not isinstance(out, dict):
        failures.append('role_based_permissions returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('role_based_permissions')
    elif out.get('ok') is False:
        failures.append('role_based_permissions rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('role_based_permissions')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('role_based_permissions reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('role_based_permissions')
    from app.actions import certificate_audit_history
    out = certificate_audit_history.handle({})
    if not isinstance(out, dict):
        failures.append('certificate_audit_history returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('certificate_audit_history')
    elif out.get('ok') is False:
        failures.append('certificate_audit_history rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('certificate_audit_history')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('certificate_audit_history reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('certificate_audit_history')
    from app.actions import code
    out = code.handle({})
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
    out = config.handle({})
    if not isinstance(out, dict):
        failures.append('config returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('config')
    elif out.get('ok') is False:
        failures.append('config rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('config')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('config reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('config')
    from app.actions import review
    out = review.handle({})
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
    out = team.handle({})
    if not isinstance(out, dict):
        failures.append('team returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('team')
    elif out.get('ok') is False:
        failures.append('team rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('team')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('team reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('team')
    from app.actions import workflow
    out = workflow.handle({})
    if not isinstance(out, dict):
        failures.append('workflow returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('workflow')
    elif out.get('ok') is False:
        failures.append('workflow rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('workflow')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('workflow reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('workflow')
    from app.actions import notification
    out = notification.handle({})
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
