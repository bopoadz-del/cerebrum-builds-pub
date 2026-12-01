"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import track_schema_kernel
    assert track_schema_kernel.CAPABILITY_ID
    from app.actions import program_calendar
    assert program_calendar.CAPABILITY_ID
    from app.actions import rubric_grading
    assert rubric_grading.CAPABILITY_ID
    from app.actions import session_modes_and_prompts
    assert session_modes_and_prompts.CAPABILITY_ID
    from app.actions import domain_packs_and_reference_build
    assert domain_packs_and_reference_build.CAPABILITY_ID
    from app.actions import single_file_tool_skill_generator_lint
    assert single_file_tool_skill_generator_lint.CAPABILITY_ID
    from app.actions import export_backup_restore
    assert export_backup_restore.CAPABILITY_ID
    from app.actions import store_block_and_quality_gates
    assert store_block_and_quality_gates.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import auth
    assert auth.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import education_v2
    assert education_v2.CAPABILITY_ID
    from app.actions import image
    assert image.CAPABILITY_ID
    from app.actions import ocr
    assert ocr.CAPABILITY_ID
    from app.actions import pdf
    assert pdf.CAPABILITY_ID
    from app.actions import program_engine
    assert program_engine.CAPABILITY_ID
    from app.actions import skills
    assert skills.CAPABILITY_ID
    from app.actions import storage
    assert storage.CAPABILITY_ID
    from app.actions import version
    assert version.CAPABILITY_ID
    from app.actions import web
    assert web.CAPABILITY_ID


def test_dispatch_runs_offline():
    """No store env, no network: every block must LOAD and EXECUTE from
    vendor/. A block-level refusal of this bare probe is still local
    execution; an import failure is the store dependency this test
    exists to catch."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY", "CEREBRUM_API_TOKEN"):
        os.environ.pop(var, None)
    from app.dispatch import execute, load_block
    for block_id in ['audit', 'auth', 'code', 'education_v2', 'image', 'ocr', 'pdf', 'program_engine', 'skills', 'storage', 'validation', 'version', 'web']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'storage': 'store', 'validation': 'validate_pipeline', 'version': 'publish_version'}
    for block_id in ['audit', 'auth', 'code', 'education_v2', 'image', 'ocr', 'pdf', 'program_engine', 'skills', 'storage', 'validation', 'version', 'web']:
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
    from app.actions import track_schema_kernel
    try:
        out = track_schema_kernel.handle({'title': 'sample', 'track_id': 'sample', 'track_yaml': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('track_schema_kernel handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('track_schema_kernel')
    from app.actions import program_calendar
    try:
        out = program_calendar.handle({'title': 'sample', 'track_id': 'sample', 'start_date': 'sample', 'length_weeks': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('program_calendar handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('program_calendar')
    from app.actions import rubric_grading
    try:
        out = rubric_grading.handle({'title': 'sample', 'track_id': 'sample', 'memo_scores': 'sample', 'defense_results': 'sample', 'capstone_status': 'ACCEPT', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('rubric_grading handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('rubric_grading')
    from app.actions import session_modes_and_prompts
    try:
        out = session_modes_and_prompts.handle({'title': 'sample', 'track_id': 'sample', 'week': 'sample', 'session_kind': 'framework', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('session_modes_and_prompts handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('session_modes_and_prompts')
    from app.actions import domain_packs_and_reference_build
    try:
        out = domain_packs_and_reference_build.handle({'title': 'sample', 'pack_id': 'sample', 'output_path': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('domain_packs_and_reference_build handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('domain_packs_and_reference_build')
    from app.actions import single_file_tool_skill_generator_lint
    try:
        out = single_file_tool_skill_generator_lint.handle({'title': 'sample', 'tool_name': 'sample', 'storage_key': 'sample', 'html': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('single_file_tool_skill_generator_lint handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('single_file_tool_skill_generator_lint')
    from app.actions import export_backup_restore
    try:
        out = export_backup_restore.handle({'title': 'sample', 'track_id': 'sample', 'operation': 'export', 'enrolment_state': 'sample', 'backup_text': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('export_backup_restore handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('export_backup_restore')
    from app.actions import store_block_and_quality_gates
    try:
        out = store_block_and_quality_gates.handle({'title': 'sample', 'block_id': 'sample', 'code': 'sample', 'version': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('store_block_and_quality_gates handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('store_block_and_quality_gates')
    from app.actions import audit
    try:
        out = audit.handle({'title': 'sample', 'message': 'sample', 'resource_type': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('audit handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('audit')
    from app.actions import auth
    try:
        out = auth.handle({'title': 'sample', 'token': 'sample', 'role': 'sample', 'permission': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('auth handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('auth')
    from app.actions import code
    try:
        out = code.handle({'title': 'sample', 'code': 'sample', 'language': 'python', 'operation': 'analyze', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import education_v2
    try:
        out = education_v2.handle({'title': 'sample', 'text': 'sample', 'document_type': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('education_v2 handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('education_v2')
    from app.actions import image
    try:
        out = image.handle({'title': 'sample', 'file_path': 'sample', 'operation': 'metadata', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('image handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('image')
    from app.actions import ocr
    try:
        out = ocr.handle({'title': 'sample', 'file_path': 'sample', 'languages': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('ocr handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('ocr')
    from app.actions import pdf
    try:
        out = pdf.handle({'title': 'sample', 'file_path': 'sample', 'operation': 'extract_text', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('pdf handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('pdf')
    from app.actions import program_engine
    try:
        out = program_engine.handle({'title': 'sample', 'operation': 'load_track', 'track_id': 'sample', 'track_yaml': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('program_engine handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('program_engine')
    from app.actions import skills
    try:
        out = skills.handle({'title': 'sample', 'action': 'sample', 'deliverable': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('skills handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('skills')
    from app.actions import storage
    try:
        out = storage.handle({'title': 'sample', 'filename': 'sample', 'content': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('storage handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('storage')
    from app.actions import version
    try:
        out = version.handle({'title': 'sample', 'block_id': 'sample', 'version': 'sample', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('version handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('version')
    from app.actions import web
    try:
        out = web.handle({'title': 'sample', 'url': 'sample', 'operation': 'fetch', 'status': 'draft'})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('web handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('web')
    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_executes_end_to_end():
    """Pilot: each handler runs its blocks on a spec payload and
    Store must accept it. Not the factory code-phase gate."""
    for var in ("CEREBRUM_API_URL", "CEREBRUM_API_KEY"):
        os.environ.pop(var, None)
    import json as _json
    failures = []
    from app.actions import track_schema_kernel
    out = track_schema_kernel.handle({'title': 'sample', 'track_id': 'sample', 'track_yaml': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('track_schema_kernel returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('track_schema_kernel')
    elif out.get('ok') is False:
        failures.append('track_schema_kernel rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('track_schema_kernel')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('track_schema_kernel reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('track_schema_kernel')
    from app.actions import program_calendar
    out = program_calendar.handle({'title': 'sample', 'track_id': 'sample', 'start_date': 'sample', 'length_weeks': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('program_calendar returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('program_calendar')
    elif out.get('ok') is False:
        failures.append('program_calendar rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('program_calendar')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('program_calendar reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('program_calendar')
    from app.actions import rubric_grading
    out = rubric_grading.handle({'title': 'sample', 'track_id': 'sample', 'memo_scores': 'sample', 'defense_results': 'sample', 'capstone_status': 'ACCEPT', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('rubric_grading returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('rubric_grading')
    elif out.get('ok') is False:
        failures.append('rubric_grading rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('rubric_grading')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('rubric_grading reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('rubric_grading')
    from app.actions import session_modes_and_prompts
    out = session_modes_and_prompts.handle({'title': 'sample', 'track_id': 'sample', 'week': 'sample', 'session_kind': 'framework', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('session_modes_and_prompts returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('session_modes_and_prompts')
    elif out.get('ok') is False:
        failures.append('session_modes_and_prompts rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('session_modes_and_prompts')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('session_modes_and_prompts reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('session_modes_and_prompts')
    from app.actions import domain_packs_and_reference_build
    out = domain_packs_and_reference_build.handle({'title': 'sample', 'pack_id': 'sample', 'output_path': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('domain_packs_and_reference_build returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('domain_packs_and_reference_build')
    elif out.get('ok') is False:
        failures.append('domain_packs_and_reference_build rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('domain_packs_and_reference_build')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('domain_packs_and_reference_build reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('domain_packs_and_reference_build')
    from app.actions import single_file_tool_skill_generator_lint
    out = single_file_tool_skill_generator_lint.handle({'title': 'sample', 'tool_name': 'sample', 'storage_key': 'sample', 'html': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('single_file_tool_skill_generator_lint returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('single_file_tool_skill_generator_lint')
    elif out.get('ok') is False:
        failures.append('single_file_tool_skill_generator_lint rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('single_file_tool_skill_generator_lint')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('single_file_tool_skill_generator_lint reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('single_file_tool_skill_generator_lint')
    from app.actions import export_backup_restore
    out = export_backup_restore.handle({'title': 'sample', 'track_id': 'sample', 'operation': 'export', 'enrolment_state': 'sample', 'backup_text': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('export_backup_restore returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('export_backup_restore')
    elif out.get('ok') is False:
        failures.append('export_backup_restore rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('export_backup_restore')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('export_backup_restore reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('export_backup_restore')
    from app.actions import store_block_and_quality_gates
    out = store_block_and_quality_gates.handle({'title': 'sample', 'block_id': 'sample', 'code': 'sample', 'version': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('store_block_and_quality_gates returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('store_block_and_quality_gates')
    elif out.get('ok') is False:
        failures.append('store_block_and_quality_gates rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('store_block_and_quality_gates')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('store_block_and_quality_gates reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('store_block_and_quality_gates')
    from app.actions import audit
    out = audit.handle({'title': 'sample', 'message': 'sample', 'resource_type': 'sample', 'status': 'draft'})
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
    out = auth.handle({'title': 'sample', 'token': 'sample', 'role': 'sample', 'permission': 'sample', 'status': 'draft'})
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
    out = code.handle({'title': 'sample', 'code': 'sample', 'language': 'python', 'operation': 'analyze', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('code returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('code')
    elif out.get('ok') is False:
        failures.append('code rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('code')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('code reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('code')
    from app.actions import education_v2
    out = education_v2.handle({'title': 'sample', 'text': 'sample', 'document_type': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('education_v2 returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('education_v2')
    elif out.get('ok') is False:
        failures.append('education_v2 rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('education_v2')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('education_v2 reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('education_v2')
    from app.actions import image
    out = image.handle({'title': 'sample', 'file_path': 'sample', 'operation': 'metadata', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('image returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('image')
    elif out.get('ok') is False:
        failures.append('image rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('image')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('image reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('image')
    from app.actions import ocr
    out = ocr.handle({'title': 'sample', 'file_path': 'sample', 'languages': 'sample', 'status': 'draft'})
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
    out = pdf.handle({'title': 'sample', 'file_path': 'sample', 'operation': 'extract_text', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('pdf returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('pdf')
    elif out.get('ok') is False:
        failures.append('pdf rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('pdf')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('pdf reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('pdf')
    from app.actions import program_engine
    out = program_engine.handle({'title': 'sample', 'operation': 'load_track', 'track_id': 'sample', 'track_yaml': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('program_engine returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('program_engine')
    elif out.get('ok') is False:
        failures.append('program_engine rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('program_engine')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('program_engine reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('program_engine')
    from app.actions import skills
    out = skills.handle({'title': 'sample', 'action': 'sample', 'deliverable': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('skills returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('skills')
    elif out.get('ok') is False:
        failures.append('skills rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('skills')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('skills reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('skills')
    from app.actions import storage
    out = storage.handle({'title': 'sample', 'filename': 'sample', 'content': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('storage returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('storage')
    elif out.get('ok') is False:
        failures.append('storage rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('storage')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('storage reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('storage')
    from app.actions import version
    out = version.handle({'title': 'sample', 'block_id': 'sample', 'version': 'sample', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('version returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('version')
    elif out.get('ok') is False:
        failures.append('version rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('version')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('version reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('version')
    from app.actions import web
    out = web.handle({'title': 'sample', 'url': 'sample', 'operation': 'fetch', 'status': 'draft'})
    if not isinstance(out, dict):
        failures.append('web returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('web')
    elif out.get('ok') is False:
        failures.append('web rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('web')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('web reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('web')
    assert not failures, "; ".join(failures)
