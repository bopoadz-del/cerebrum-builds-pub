"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import project_site_register
    assert project_site_register.CAPABILITY_ID
    from app.actions import defects_site_qa_log
    assert defects_site_qa_log.CAPABILITY_ID
    from app.actions import document_qa_grounded
    assert document_qa_grounded.CAPABILITY_ID
    from app.actions import team_accounts_login
    assert team_accounts_login.CAPABILITY_ID
    from app.actions import change_audit_trail
    assert change_audit_trail.CAPABILITY_ID
    from app.actions import upload_file_storage
    assert upload_file_storage.CAPABILITY_ID
    from app.actions import simple_site_alerts
    assert simple_site_alerts.CAPABILITY_ID
    from app.actions import billing
    assert billing.CAPABILITY_ID
    from app.actions import bim
    assert bim.CAPABILITY_ID
    from app.actions import bim_extractor
    assert bim_extractor.CAPABILITY_ID
    from app.actions import boq_processor
    assert boq_processor.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import construction
    assert construction.CAPABILITY_ID
    from app.actions import construction_advisor
    assert construction_advisor.CAPABILITY_ID
    from app.actions import construction_v2
    assert construction_v2.CAPABILITY_ID
    from app.actions import dashboard
    assert dashboard.CAPABILITY_ID
    from app.actions import drawing_qto
    assert drawing_qto.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import formula_executor
    assert formula_executor.CAPABILITY_ID
    from app.actions import historical_benchmark
    assert historical_benchmark.CAPABILITY_ID
    from app.actions import image
    assert image.CAPABILITY_ID
    from app.actions import jetson_gateway
    assert jetson_gateway.CAPABILITY_ID
    from app.actions import learning_engine
    assert learning_engine.CAPABILITY_ID
    from app.actions import microsoft_365
    assert microsoft_365.CAPABILITY_ID
    from app.actions import ocr
    assert ocr.CAPABILITY_ID
    from app.actions import pdf
    assert pdf.CAPABILITY_ID
    from app.actions import primavera_parser
    assert primavera_parser.CAPABILITY_ID
    from app.actions import project_reasoner
    assert project_reasoner.CAPABILITY_ID
    from app.actions import recommendation_template
    assert recommendation_template.CAPABILITY_ID
    from app.actions import smart_orchestrator
    assert smart_orchestrator.CAPABILITY_ID
    from app.actions import spec_analyzer
    assert spec_analyzer.CAPABILITY_ID
    from app.actions import sympy_reasoning
    assert sympy_reasoning.CAPABILITY_ID
    from app.actions import team
    assert team.CAPABILITY_ID
    from app.actions import local_drive
    assert local_drive.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'billing', 'bim', 'bim_extractor', 'boq_processor', 'code', 'construction', 'construction_advisor', 'construction_v2', 'dashboard', 'database', 'drawing_qto', 'email', 'formula_executor', 'historical_benchmark', 'image', 'jetson_gateway', 'knowledge', 'learning_engine', 'local_drive', 'microsoft_365', 'notification', 'ocr', 'pdf', 'primavera_parser', 'project_reasoner', 'recommendation_template', 'smart_orchestrator', 'spec_analyzer', 'storage', 'sympy_reasoning', 'team']:
        load_block(block_id)
    actions = {'audit': 'log', 'billing': 'record_usage', 'bim': 'index_folder', 'dashboard': 'render', 'database': 'query', 'email': 'send', 'knowledge': 'ask', 'notification': 'send', 'storage': 'store', 'team': 'create_team'}
    for block_id in ['audit', 'billing', 'bim', 'bim_extractor', 'boq_processor', 'code', 'construction', 'construction_advisor', 'construction_v2', 'dashboard', 'database', 'drawing_qto', 'email', 'formula_executor', 'historical_benchmark', 'image', 'jetson_gateway', 'knowledge', 'learning_engine', 'local_drive', 'microsoft_365', 'notification', 'ocr', 'pdf', 'primavera_parser', 'project_reasoner', 'recommendation_template', 'smart_orchestrator', 'spec_analyzer', 'storage', 'sympy_reasoning', 'team']:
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
    from app.actions import project_site_register
    try:
        out = project_site_register.handle({'name': 'sample', 'site_address': 'sample', 'suburb': 'sample', 'client': 'sample', 'start_date': '2026-09-03', 'stage': 'planning'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('project_site_register handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('project_site_register')
    from app.actions import defects_site_qa_log
    try:
        out = defects_site_qa_log.handle({'description': 'sample', 'trade': 'civil', 'level_or_grid': 'sample', 'priority': 'low', 'assignee': 'sample', 'photo': 'sample', 'status': 'open', 'close_out_note': 'sample', 'project': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('defects_site_qa_log handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('defects_site_qa_log')
    from app.actions import document_qa_grounded
    try:
        out = document_qa_grounded.handle({'question': 'sample', 'project': 'sample', 'documents': 'sample', 'answer': 'sample', 'source_document': 'sample', 'source_page': 1, 'refused': True})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('document_qa_grounded handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('document_qa_grounded')
    from app.actions import team_accounts_login
    try:
        out = team_accounts_login.handle({'email': 'guest@example.com', 'password': 'sample', 'role': 'site_supervisor', 'organisation': 'sample', 'mode': 'create_account', 'password_hash': 'sample', 'salt': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team_accounts_login handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team_accounts_login')
    from app.actions import change_audit_trail
    try:
        out = change_audit_trail.handle({'actor': 'sample', 'action': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('change_audit_trail handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('change_audit_trail')
    from app.actions import upload_file_storage
    try:
        out = upload_file_storage.handle({'filename': 'sample', 'content': 'sample', 'content_type': 'sample', 'purpose': 'sample', 'file_id': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('upload_file_storage handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('upload_file_storage')
    from app.actions import simple_site_alerts
    try:
        out = simple_site_alerts.handle({'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'channel': 'email'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('simple_site_alerts handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('simple_site_alerts')
    from app.actions import billing
    try:
        out = billing.handle({'account_id': 'sample', 'metric': 'sample', 'quantity': 1, 'plan': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('billing handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('billing')
    from app.actions import bim
    try:
        out = bim.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('bim handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('bim')
    from app.actions import bim_extractor
    try:
        out = bim_extractor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('bim_extractor handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('bim_extractor')
    from app.actions import boq_processor
    try:
        out = boq_processor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('boq_processor handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('boq_processor')
    from app.actions import code
    try:
        out = code.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import construction
    try:
        out = construction.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction')
    from app.actions import construction_advisor
    try:
        out = construction_advisor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction_advisor handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction_advisor')
    from app.actions import construction_v2
    try:
        out = construction_v2.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('construction_v2 handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('construction_v2')
    from app.actions import dashboard
    try:
        out = dashboard.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('dashboard handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('dashboard')
    from app.actions import drawing_qto
    try:
        out = drawing_qto.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('drawing_qto handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('drawing_qto')
    from app.actions import email
    try:
        out = email.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('email handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('email')
    from app.actions import formula_executor
    try:
        out = formula_executor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('formula_executor handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('formula_executor')
    from app.actions import historical_benchmark
    try:
        out = historical_benchmark.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('historical_benchmark handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('historical_benchmark')
    from app.actions import image
    try:
        out = image.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('image handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('image')
    from app.actions import jetson_gateway
    try:
        out = jetson_gateway.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('jetson_gateway handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('jetson_gateway')
    from app.actions import learning_engine
    try:
        out = learning_engine.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('learning_engine handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('learning_engine')
    from app.actions import microsoft_365
    try:
        out = microsoft_365.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('microsoft_365 handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('microsoft_365')
    from app.actions import ocr
    try:
        out = ocr.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('ocr handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('ocr')
    from app.actions import pdf
    try:
        out = pdf.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('pdf handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('pdf')
    from app.actions import primavera_parser
    try:
        out = primavera_parser.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('primavera_parser handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('primavera_parser')
    from app.actions import project_reasoner
    try:
        out = project_reasoner.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('project_reasoner handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('project_reasoner')
    from app.actions import recommendation_template
    try:
        out = recommendation_template.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('recommendation_template handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('recommendation_template')
    from app.actions import smart_orchestrator
    try:
        out = smart_orchestrator.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('smart_orchestrator handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('smart_orchestrator')
    from app.actions import spec_analyzer
    try:
        out = spec_analyzer.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('spec_analyzer handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('spec_analyzer')
    from app.actions import sympy_reasoning
    try:
        out = sympy_reasoning.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('sympy_reasoning handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('sympy_reasoning')
    from app.actions import team
    try:
        out = team.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team')
    from app.actions import local_drive
    try:
        out = local_drive.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('local_drive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('local_drive')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import project_site_register
    out = project_site_register.handle({'name': 'sample', 'site_address': 'sample', 'suburb': 'sample', 'client': 'sample', 'start_date': '2026-09-03', 'stage': 'planning'})
    if not isinstance(out, dict):
        failures.append('project_site_register returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('project_site_register')
    elif out.get('ok') is False:
        failures.append('project_site_register rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('project_site_register')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('project_site_register reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('project_site_register')
    from app.actions import defects_site_qa_log
    out = defects_site_qa_log.handle({'description': 'sample', 'trade': 'civil', 'level_or_grid': 'sample', 'priority': 'low', 'assignee': 'sample', 'photo': 'sample', 'status': 'open', 'close_out_note': 'sample', 'project': 'sample'})
    if not isinstance(out, dict):
        failures.append('defects_site_qa_log returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('defects_site_qa_log')
    elif out.get('ok') is False:
        failures.append('defects_site_qa_log rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('defects_site_qa_log')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('defects_site_qa_log reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('defects_site_qa_log')
    from app.actions import document_qa_grounded
    out = document_qa_grounded.handle({'question': 'sample', 'project': 'sample', 'documents': 'sample', 'answer': 'sample', 'source_document': 'sample', 'source_page': 1, 'refused': True})
    if not isinstance(out, dict):
        failures.append('document_qa_grounded returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('document_qa_grounded')
    elif out.get('ok') is False:
        failures.append('document_qa_grounded rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('document_qa_grounded')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('document_qa_grounded reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('document_qa_grounded')
    from app.actions import team_accounts_login
    out = team_accounts_login.handle({'email': 'guest@example.com', 'password': 'sample', 'role': 'site_supervisor', 'organisation': 'sample', 'mode': 'create_account', 'password_hash': 'sample', 'salt': 'sample'})
    if not isinstance(out, dict):
        failures.append('team_accounts_login returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('team_accounts_login')
    elif out.get('ok') is False:
        failures.append('team_accounts_login rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('team_accounts_login')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('team_accounts_login reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('team_accounts_login')
    from app.actions import change_audit_trail
    out = change_audit_trail.handle({'actor': 'sample', 'action': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'})
    if not isinstance(out, dict):
        failures.append('change_audit_trail returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('change_audit_trail')
    elif out.get('ok') is False:
        failures.append('change_audit_trail rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('change_audit_trail')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('change_audit_trail reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('change_audit_trail')
    from app.actions import upload_file_storage
    out = upload_file_storage.handle({'filename': 'sample', 'content': 'sample', 'content_type': 'sample', 'purpose': 'sample', 'file_id': 'sample'})
    if not isinstance(out, dict):
        failures.append('upload_file_storage returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('upload_file_storage')
    elif out.get('ok') is False:
        failures.append('upload_file_storage rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('upload_file_storage')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('upload_file_storage reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('upload_file_storage')
    from app.actions import simple_site_alerts
    out = simple_site_alerts.handle({'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'channel': 'email'})
    if not isinstance(out, dict):
        failures.append('simple_site_alerts returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('simple_site_alerts')
    elif out.get('ok') is False:
        failures.append('simple_site_alerts rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('simple_site_alerts')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('simple_site_alerts reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('simple_site_alerts')
    from app.actions import billing
    out = billing.handle({'account_id': 'sample', 'metric': 'sample', 'quantity': 1, 'plan': 'sample'})
    if not isinstance(out, dict):
        failures.append('billing returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('billing')
    elif out.get('ok') is False:
        failures.append('billing rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('billing')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('billing reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('billing')
    from app.actions import bim
    out = bim.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('bim returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('bim')
    elif out.get('ok') is False:
        failures.append('bim rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('bim')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('bim reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('bim')
    from app.actions import bim_extractor
    out = bim_extractor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('bim_extractor returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('bim_extractor')
    elif out.get('ok') is False:
        failures.append('bim_extractor rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('bim_extractor')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('bim_extractor reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('bim_extractor')
    from app.actions import boq_processor
    out = boq_processor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('boq_processor returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('boq_processor')
    elif out.get('ok') is False:
        failures.append('boq_processor rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('boq_processor')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('boq_processor reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('boq_processor')
    from app.actions import code
    out = code.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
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
    out = construction.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('construction returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction')
    elif out.get('ok') is False:
        failures.append('construction rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction')
    from app.actions import construction_advisor
    out = construction_advisor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('construction_advisor returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction_advisor')
    elif out.get('ok') is False:
        failures.append('construction_advisor rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction_advisor')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction_advisor reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction_advisor')
    from app.actions import construction_v2
    out = construction_v2.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('construction_v2 returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('construction_v2')
    elif out.get('ok') is False:
        failures.append('construction_v2 rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('construction_v2')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('construction_v2 reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('construction_v2')
    from app.actions import dashboard
    out = dashboard.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('dashboard returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('dashboard')
    elif out.get('ok') is False:
        failures.append('dashboard rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('dashboard')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('dashboard reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('dashboard')
    from app.actions import drawing_qto
    out = drawing_qto.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('drawing_qto returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('drawing_qto')
    elif out.get('ok') is False:
        failures.append('drawing_qto rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('drawing_qto')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('drawing_qto reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('drawing_qto')
    from app.actions import email
    out = email.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('email returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('email')
    elif out.get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('email')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('email reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('email')
    from app.actions import formula_executor
    out = formula_executor.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('formula_executor returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('formula_executor')
    elif out.get('ok') is False:
        failures.append('formula_executor rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('formula_executor')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('formula_executor reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('formula_executor')
    from app.actions import historical_benchmark
    out = historical_benchmark.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('historical_benchmark returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('historical_benchmark')
    elif out.get('ok') is False:
        failures.append('historical_benchmark rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('historical_benchmark')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('historical_benchmark reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('historical_benchmark')
    from app.actions import image
    out = image.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('image returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('image')
    elif out.get('ok') is False:
        failures.append('image rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('image')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('image reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('image')
    from app.actions import jetson_gateway
    out = jetson_gateway.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('jetson_gateway returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('jetson_gateway')
    elif out.get('ok') is False:
        failures.append('jetson_gateway rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('jetson_gateway')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('jetson_gateway reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('jetson_gateway')
    from app.actions import learning_engine
    out = learning_engine.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('learning_engine returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('learning_engine')
    elif out.get('ok') is False:
        failures.append('learning_engine rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('learning_engine')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('learning_engine reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('learning_engine')
    from app.actions import microsoft_365
    out = microsoft_365.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('microsoft_365 returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('microsoft_365')
    elif out.get('ok') is False:
        failures.append('microsoft_365 rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('microsoft_365')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('microsoft_365 reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('microsoft_365')
    from app.actions import ocr
    out = ocr.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('ocr returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('ocr')
    elif out.get('ok') is False:
        failures.append('ocr rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('ocr')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('ocr reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('ocr')
    from app.actions import pdf
    out = pdf.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('pdf returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('pdf')
    elif out.get('ok') is False:
        failures.append('pdf rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('pdf')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('pdf reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('pdf')
    from app.actions import primavera_parser
    out = primavera_parser.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('primavera_parser returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('primavera_parser')
    elif out.get('ok') is False:
        failures.append('primavera_parser rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('primavera_parser')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('primavera_parser reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('primavera_parser')
    from app.actions import project_reasoner
    out = project_reasoner.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('project_reasoner returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('project_reasoner')
    elif out.get('ok') is False:
        failures.append('project_reasoner rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('project_reasoner')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('project_reasoner reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('project_reasoner')
    from app.actions import recommendation_template
    out = recommendation_template.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('recommendation_template returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('recommendation_template')
    elif out.get('ok') is False:
        failures.append('recommendation_template rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('recommendation_template')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('recommendation_template reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('recommendation_template')
    from app.actions import smart_orchestrator
    out = smart_orchestrator.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('smart_orchestrator returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('smart_orchestrator')
    elif out.get('ok') is False:
        failures.append('smart_orchestrator rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('smart_orchestrator')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('smart_orchestrator reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('smart_orchestrator')
    from app.actions import spec_analyzer
    out = spec_analyzer.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('spec_analyzer returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('spec_analyzer')
    elif out.get('ok') is False:
        failures.append('spec_analyzer rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('spec_analyzer')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('spec_analyzer reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('spec_analyzer')
    from app.actions import sympy_reasoning
    out = sympy_reasoning.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('sympy_reasoning returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('sympy_reasoning')
    elif out.get('ok') is False:
        failures.append('sympy_reasoning rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('sympy_reasoning')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('sympy_reasoning reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('sympy_reasoning')
    from app.actions import team
    out = team.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('team returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('team')
    elif out.get('ok') is False:
        failures.append('team rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('team')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('team reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('team')
    from app.actions import local_drive
    out = local_drive.handle({'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'})
    if not isinstance(out, dict):
        failures.append('local_drive returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('local_drive')
    elif out.get('ok') is False:
        failures.append('local_drive rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('local_drive')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('local_drive reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('local_drive')
    assert not failures, "; ".join(failures)
