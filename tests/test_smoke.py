"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import add_stock_item
    assert add_stock_item.CAPABILITY_ID
    from app.actions import update_item_quantity
    assert update_item_quantity.CAPABILITY_ID
    from app.actions import low_stock_list
    assert low_stock_list.CAPABILITY_ID
    from app.actions import local_stock_store
    assert local_stock_store.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'local_drive']:
        load_block(block_id)
    actions = {'audit': 'log'}
    for block_id in ['audit', 'local_drive']:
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
    from app.actions import add_stock_item
    try:
        out = add_stock_item.handle({'name': 'sample', 'quantity': 1, 'reorder_level': 1})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('add_stock_item handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('add_stock_item')
    from app.actions import update_item_quantity
    try:
        out = update_item_quantity.handle({'name': 'sample', 'quantity': 1})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('update_item_quantity handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('update_item_quantity')
    from app.actions import low_stock_list
    try:
        out = low_stock_list.handle({'as_of': '2026-09-03T10:00:00', 'max_items': 1})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('low_stock_list handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('low_stock_list')
    from app.actions import local_stock_store
    try:
        out = local_stock_store.handle({'name': 'sample', 'quantity': 1, 'reorder_level': 1})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('local_stock_store handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('local_stock_store')
    from app.actions import audit
    try:
        out = audit.handle({'action': 'log', 'event': 'sample', 'resource_type': 'sample', 'details': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import add_stock_item
    out = add_stock_item.handle({'name': 'sample', 'quantity': 1, 'reorder_level': 1})
    if not isinstance(out, dict):
        failures.append('add_stock_item returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('add_stock_item')
    elif out.get('ok') is False:
        failures.append('add_stock_item rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('add_stock_item')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('add_stock_item reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('add_stock_item')
    from app.actions import update_item_quantity
    out = update_item_quantity.handle({'name': 'sample', 'quantity': 1})
    if not isinstance(out, dict):
        failures.append('update_item_quantity returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('update_item_quantity')
    elif out.get('ok') is False:
        failures.append('update_item_quantity rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('update_item_quantity')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('update_item_quantity reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('update_item_quantity')
    from app.actions import low_stock_list
    out = low_stock_list.handle({'as_of': '2026-09-03T10:00:00', 'max_items': 1})
    if not isinstance(out, dict):
        failures.append('low_stock_list returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('low_stock_list')
    elif out.get('ok') is False:
        failures.append('low_stock_list rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('low_stock_list')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('low_stock_list reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('low_stock_list')
    from app.actions import local_stock_store
    out = local_stock_store.handle({'name': 'sample', 'quantity': 1, 'reorder_level': 1})
    if not isinstance(out, dict):
        failures.append('local_stock_store returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('local_stock_store')
    elif out.get('ok') is False:
        failures.append('local_stock_store rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('local_stock_store')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('local_stock_store reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('local_stock_store')
    from app.actions import audit
    out = audit.handle({'action': 'log', 'event': 'sample', 'resource_type': 'sample', 'details': 'sample'})
    if not isinstance(out, dict):
        failures.append('audit returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('audit')
    elif out.get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('audit')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('audit reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('audit')
    assert not failures, "; ".join(failures)
