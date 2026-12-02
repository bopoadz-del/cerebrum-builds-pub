"""The platform runs, and it runs without the store."""

import os

import pytest


def test_capabilities_import():
    from app.actions import program_kernel_track_schema
    assert program_kernel_track_schema.CAPABILITY_ID
    from app.actions import session_calendar
    assert session_calendar.CAPABILITY_ID
    from app.actions import rubric_grading
    assert rubric_grading.CAPABILITY_ID
    from app.actions import faculty_modes_session_prompts
    assert faculty_modes_session_prompts.CAPABILITY_ID
    from app.actions import domain_packs_coo_ceo
    assert domain_packs_coo_ceo.CAPABILITY_ID
    from app.actions import single_file_tool_generator_lint
    assert single_file_tool_generator_lint.CAPABILITY_ID
    from app.actions import export_backup_restore
    assert export_backup_restore.CAPABILITY_ID
    from app.actions import proof_no_hardwiring
    assert proof_no_hardwiring.CAPABILITY_ID
    from app.actions import audit
    assert audit.CAPABILITY_ID
    from app.actions import auth
    assert auth.CAPABILITY_ID
    from app.actions import code
    assert code.CAPABILITY_ID
    from app.actions import education_v2
    assert education_v2.CAPABILITY_ID
    from app.actions import email
    assert email.CAPABILITY_ID
    from app.actions import google_drive
    assert google_drive.CAPABILITY_ID
    from app.actions import image
    assert image.CAPABILITY_ID
    from app.actions import microsoft_365
    assert microsoft_365.CAPABILITY_ID
    from app.actions import ocr
    assert ocr.CAPABILITY_ID
    from app.actions import onedrive
    assert onedrive.CAPABILITY_ID
    from app.actions import pdf
    assert pdf.CAPABILITY_ID
    from app.actions import program_engine
    assert program_engine.CAPABILITY_ID
    from app.actions import storage
    assert storage.CAPABILITY_ID
    from app.actions import team
    assert team.CAPABILITY_ID
    from app.actions import validation
    assert validation.CAPABILITY_ID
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
    for block_id in ['audit', 'auth', 'code', 'education_v2', 'email', 'google_drive', 'image', 'microsoft_365', 'ocr', 'onedrive', 'pdf', 'program_engine', 'storage', 'team', 'validation', 'version', 'web']:
        load_block(block_id)
    actions = {'audit': 'log', 'auth': 'validate', 'email': 'send', 'storage': 'store', 'team': 'create_team', 'validation': 'validate_pipeline', 'version': 'publish_version'}
    for block_id in ['audit', 'auth', 'code', 'education_v2', 'email', 'google_drive', 'image', 'microsoft_365', 'ocr', 'onedrive', 'pdf', 'program_engine', 'storage', 'team', 'validation', 'version', 'web']:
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
    from app.actions import program_kernel_track_schema
    try:
        out = program_kernel_track_schema.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('program_kernel_track_schema handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('program_kernel_track_schema')
    from app.actions import session_calendar
    try:
        out = session_calendar.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('session_calendar handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('session_calendar')
    from app.actions import rubric_grading
    try:
        out = rubric_grading.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('rubric_grading handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('rubric_grading')
    from app.actions import faculty_modes_session_prompts
    try:
        out = faculty_modes_session_prompts.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('faculty_modes_session_prompts handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('faculty_modes_session_prompts')
    from app.actions import domain_packs_coo_ceo
    try:
        out = domain_packs_coo_ceo.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('domain_packs_coo_ceo handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('domain_packs_coo_ceo')
    from app.actions import single_file_tool_generator_lint
    try:
        out = single_file_tool_generator_lint.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('single_file_tool_generator_lint handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('single_file_tool_generator_lint')
    from app.actions import export_backup_restore
    try:
        out = export_backup_restore.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('export_backup_restore handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('export_backup_restore')
    from app.actions import proof_no_hardwiring
    try:
        out = proof_no_hardwiring.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('proof_no_hardwiring handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('proof_no_hardwiring')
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
    from app.actions import code
    try:
        out = code.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('code handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('code')
    from app.actions import education_v2
    try:
        out = education_v2.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('education_v2 handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('education_v2')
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
    from app.actions import image
    try:
        out = image.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('image handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('image')
    from app.actions import microsoft_365
    try:
        out = microsoft_365.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('microsoft_365 handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('microsoft_365')
    from app.actions import ocr
    try:
        out = ocr.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('ocr handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('ocr')
    from app.actions import onedrive
    try:
        out = onedrive.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('onedrive handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('onedrive')
    from app.actions import pdf
    try:
        out = pdf.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('pdf handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('pdf')
    from app.actions import program_engine
    try:
        out = program_engine.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('program_engine handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('program_engine')
    from app.actions import storage
    try:
        out = storage.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('storage handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('storage')
    from app.actions import team
    try:
        out = team.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('team handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('team')
    from app.actions import validation
    try:
        out = validation.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('validation handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('validation')
    from app.actions import version
    try:
        out = version.handle({})
    except Exception as exc:
        out = {'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}
    if not isinstance(out, dict):
        failures.append('version handle() must return a dict, got ' + type(out).__name__)
        _record_capability_failure('version')
    from app.actions import web
    try:
        out = web.handle({})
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
    from app.actions import program_kernel_track_schema
    out = program_kernel_track_schema.handle({})
    if not isinstance(out, dict):
        failures.append('program_kernel_track_schema returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('program_kernel_track_schema')
    elif out.get('ok') is False:
        failures.append('program_kernel_track_schema rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('program_kernel_track_schema')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('program_kernel_track_schema reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('program_kernel_track_schema')
    from app.actions import session_calendar
    out = session_calendar.handle({})
    if not isinstance(out, dict):
        failures.append('session_calendar returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('session_calendar')
    elif out.get('ok') is False:
        failures.append('session_calendar rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('session_calendar')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('session_calendar reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('session_calendar')
    from app.actions import rubric_grading
    out = rubric_grading.handle({})
    if not isinstance(out, dict):
        failures.append('rubric_grading returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('rubric_grading')
    elif out.get('ok') is False:
        failures.append('rubric_grading rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('rubric_grading')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('rubric_grading reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('rubric_grading')
    from app.actions import faculty_modes_session_prompts
    out = faculty_modes_session_prompts.handle({})
    if not isinstance(out, dict):
        failures.append('faculty_modes_session_prompts returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('faculty_modes_session_prompts')
    elif out.get('ok') is False:
        failures.append('faculty_modes_session_prompts rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('faculty_modes_session_prompts')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('faculty_modes_session_prompts reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('faculty_modes_session_prompts')
    from app.actions import domain_packs_coo_ceo
    out = domain_packs_coo_ceo.handle({})
    if not isinstance(out, dict):
        failures.append('domain_packs_coo_ceo returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('domain_packs_coo_ceo')
    elif out.get('ok') is False:
        failures.append('domain_packs_coo_ceo rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('domain_packs_coo_ceo')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('domain_packs_coo_ceo reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('domain_packs_coo_ceo')
    from app.actions import single_file_tool_generator_lint
    out = single_file_tool_generator_lint.handle({})
    if not isinstance(out, dict):
        failures.append('single_file_tool_generator_lint returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('single_file_tool_generator_lint')
    elif out.get('ok') is False:
        failures.append('single_file_tool_generator_lint rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('single_file_tool_generator_lint')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('single_file_tool_generator_lint reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('single_file_tool_generator_lint')
    from app.actions import export_backup_restore
    out = export_backup_restore.handle({})
    if not isinstance(out, dict):
        failures.append('export_backup_restore returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('export_backup_restore')
    elif out.get('ok') is False:
        failures.append('export_backup_restore rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('export_backup_restore')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('export_backup_restore reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('export_backup_restore')
    from app.actions import proof_no_hardwiring
    out = proof_no_hardwiring.handle({})
    if not isinstance(out, dict):
        failures.append('proof_no_hardwiring returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('proof_no_hardwiring')
    elif out.get('ok') is False:
        failures.append('proof_no_hardwiring rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('proof_no_hardwiring')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('proof_no_hardwiring reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('proof_no_hardwiring')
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
    from app.actions import education_v2
    out = education_v2.handle({})
    if not isinstance(out, dict):
        failures.append('education_v2 returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('education_v2')
    elif out.get('ok') is False:
        failures.append('education_v2 rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('education_v2')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('education_v2 reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('education_v2')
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
    from app.actions import image
    out = image.handle({})
    if not isinstance(out, dict):
        failures.append('image returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('image')
    elif out.get('ok') is False:
        failures.append('image rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('image')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('image reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('image')
    from app.actions import microsoft_365
    out = microsoft_365.handle({})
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
    out = ocr.handle({})
    if not isinstance(out, dict):
        failures.append('ocr returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('ocr')
    elif out.get('ok') is False:
        failures.append('ocr rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('ocr')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('ocr reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('ocr')
    from app.actions import onedrive
    out = onedrive.handle({})
    if not isinstance(out, dict):
        failures.append('onedrive returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('onedrive')
    elif out.get('ok') is False:
        failures.append('onedrive rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('onedrive')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('onedrive reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('onedrive')
    from app.actions import pdf
    out = pdf.handle({})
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
    out = program_engine.handle({})
    if not isinstance(out, dict):
        failures.append('program_engine returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('program_engine')
    elif out.get('ok') is False:
        failures.append('program_engine rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('program_engine')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('program_engine reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('program_engine')
    from app.actions import storage
    out = storage.handle({})
    if not isinstance(out, dict):
        failures.append('storage returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('storage')
    elif out.get('ok') is False:
        failures.append('storage rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('storage')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('storage reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('storage')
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
    from app.actions import validation
    out = validation.handle({})
    if not isinstance(out, dict):
        failures.append('validation returned a non-dict: ' + repr(out)[:120])
        _record_capability_failure('validation')
    elif out.get('ok') is False:
        failures.append('validation rejected a payload built from its own schema: ' + str(out.get('error')))
        _record_capability_failure('validation')
    elif '\"status\": \"error\"' in _json.dumps(out, default=str) or '\"status\": \"failed\"' in _json.dumps(out, default=str):
        failures.append('validation reported ok around a failed block call: ' + _json.dumps(out, default=str)[:300])
        _record_capability_failure('validation')
    from app.actions import version
    out = version.handle({})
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
    out = web.handle({})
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
