"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import product_core
    assert product_core.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import auth
    assert auth.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import config
    assert config.CAPABILITY_ID
    from app.actions import database
    assert database.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import image
    assert image.CAPABILITY_ID
    from app.actions import notification
    assert notification.CAPABILITY_ID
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
    for block_id in ['audit', 'auth', 'code', 'config', 'database', 'email', 'image', 'notification', 'webhook']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'config': 'get', 'database': 'query', 'email': 'send', 'notification': 'send'}
    for block_id in ['audit', 'auth', 'code', 'config', 'database', 'email', 'image', 'notification', 'webhook']:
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
    from app.actions import product_core
    try:
        out = product_core.handle({'question': 'sample', 'answer_text': 'sample', 'citation_file': 'sample', 'citation_location': 'sample', 'authority_label': 'Certified', 'formula_id': 'universal:break_even_revenue_v1', 'source_text': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('product_core handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('product_core')
    from app.actions import audit
    try:
        out = audit.handle({'event': 'sample', 'category': 'auth', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import auth
    try:
        out = auth.handle({'api_key': 'sample', 'principal': 'sample', 'owner': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('auth handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('auth')
    from app.actions import code
    try:
        out = code.handle({'source': 'sample', 'language': 'python', 'operation': 'analyze'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import config
    try:
        out = config.handle({'block': 'sample', 'key': 'sample', 'value': 'email', 'scope': 'platform'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('config handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('config')
    from app.actions import database
    try:
        out = database.handle({'statement': 'sample', 'table_name': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('database handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('database')
    from app.actions import email
    try:
        out = email.handle({'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    from app.actions import image
    try:
        out = image.handle({'file_path': 'sample', 'operation': 'metadata'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('image handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('image')
    from app.actions import notification
    try:
        out = notification.handle({'channel': 'webhook', 'message': 'sample', 'recipient': 'guest@example.com'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('notification handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('notification')
    from app.actions import webhook
    try:
        out = webhook.handle({'name': 'sample', 'url': 'sample', 'event': 'sample', 'payload': 'sample'})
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
    from app.actions import product_core
    out = product_core.handle({'question': 'sample', 'answer_text': 'sample', 'citation_file': 'sample', 'citation_location': 'sample', 'authority_label': 'Certified', 'formula_id': 'universal:break_even_revenue_v1', 'source_text': 'sample'})
    if not isinstance(out, dict):
        failures.append('product_core returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('product_core')
    elif out.get('ok') is False:
        failures.append('product_core rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('product_core')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('product_core reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('product_core')
    from app.actions import audit
    out = audit.handle({'event': 'sample', 'category': 'auth', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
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
    out = auth.handle({'api_key': 'sample', 'principal': 'sample', 'owner': 'sample'})
    if not isinstance(out, dict):
        failures.append('auth returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('auth')
    elif out.get('ok') is False:
        failures.append('auth rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('auth')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('auth reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('auth')
    from app.actions import code
    out = code.handle({'source': 'sample', 'language': 'python', 'operation': 'analyze'})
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
    out = config.handle({'block': 'sample', 'key': 'sample', 'value': 'email', 'scope': 'platform'})
    if not isinstance(out, dict):
        failures.append('config returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('config')
    elif out.get('ok') is False:
        failures.append('config rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('config')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('config reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('config')
    from app.actions import database
    out = database.handle({'statement': 'sample', 'table_name': 'sample'})
    if not isinstance(out, dict):
        failures.append('database returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('database')
    elif out.get('ok') is False:
        failures.append('database rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('database')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('database reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('database')
    from app.actions import email
    out = email.handle({'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'})
    if not isinstance(out, dict):
        failures.append('email returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('email')
    elif out.get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('email')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('email reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('email')
    from app.actions import image
    out = image.handle({'file_path': 'sample', 'operation': 'metadata'})
    if not isinstance(out, dict):
        failures.append('image returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('image')
    elif out.get('ok') is False:
        failures.append('image rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('image')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('image reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('image')
    from app.actions import notification
    out = notification.handle({'channel': 'webhook', 'message': 'sample', 'recipient': 'guest@example.com'})
    if not isinstance(out, dict):
        failures.append('notification returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('notification')
    elif out.get('ok') is False:
        failures.append('notification rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('notification')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('notification reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('notification')
    from app.actions import webhook
    out = webhook.handle({'name': 'sample', 'url': 'sample', 'event': 'sample', 'payload': 'sample'})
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
