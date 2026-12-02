"""The HTTP surface answers, and what it answers has the right shape."""

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
AUTH = {'Authorization': 'Bearer ' + __import__('os').environ.get('PLATFORM_TOKEN', 'dev-local-token')}


def _listed(payload):
    """The records a list route answered -- by shape, never a guessed key."""
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict) or payload.get('ok') is False:
        return []
    out = []
    for value in payload.values():
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            out.extend(value)
    return out


import dataclasses as _dataclasses
import json as _json

_SAMPLE_BY_TYPE = {'str': 'sample', 'int': 1, 'float': 1.5, 'bool': True}
_ACCEPT_STATUSES = (200,)
_OK_KEY = 'ok'


def _model_of(capability_id):
    try:
        from app.models import MODELS
    except Exception:
        return None
    return MODELS.get(capability_id)


def _field_sample(capability_id, field):
    """A value the product's own model declares acceptable for ``field``."""
    cls = _model_of(capability_id)
    if cls is None:
        return None
    rules = (getattr(cls, 'CONSTRAINTS', {}) or {}).get(field) or {}
    allowed = rules.get('allowed_values')
    if allowed:
        return allowed[0]
    default = None
    if _dataclasses.is_dataclass(cls):
        attr = (getattr(cls, '_FIELD_PY', {}) or {}).get(field, field)
        for f in _dataclasses.fields(cls):
            if f.name != attr:
                continue
            if f.default is not _dataclasses.MISSING:
                default = f.default
            elif f.default_factory is not _dataclasses.MISSING:
                default = f.default_factory()
    low = rules.get('min')
    if default not in (None, '') and not isinstance(default, bool):
        if not isinstance(default, (int, float)) or default:
            if low is None or not isinstance(default, (int, float)) or default >= low:
                return default
    sample = _SAMPLE_BY_TYPE.get(type(default).__name__, _SAMPLE_BY_TYPE['str'])
    if low is not None and isinstance(sample, (int, float)) and sample < low:
        sample = low
    return sample


def _sample_payload_for(capability_id, base):
    """The Factory spec sample, completed with every field the product's
    own model declares required and the sample lacks."""
    payload = dict(base or {})
    cls = _model_of(capability_id)
    if cls is None:
        return payload
    constraints = getattr(cls, 'CONSTRAINTS', {}) or {}
    for name in list(getattr(cls, 'FIELDS', []) or []):
        if not (constraints.get(name) or {}).get('required'):
            continue
        if payload.get(name) in (None, ''):
            value = _field_sample(capability_id, name)
            if value not in (None, ''):
                payload[name] = value
    return payload


def _rejection(resp):
    """The rejection as data: (field, reason, allowed) or None. Read from
    the structured rejection the product states -- headers on a 422,
    keys on an ok:false body -- never from prose or JSON text, so no
    token in a response body can leak into a payload."""
    field = resp.headers.get('X-Rejected-Field')
    if field is not None:
        try:
            field = _json.loads(field)
        except ValueError:
            return None
        reason = resp.headers.get('X-Rejection-Reason')
        allowed = resp.headers.get('X-Allowed-Values')
        try:
            allowed = _json.loads(allowed) if allowed is not None else None
        except ValueError:
            allowed = None
        return field, reason, allowed
    try:
        body = resp.json()
    except Exception:
        return None
    return _body_rejection(body)


def _body_rejection(body):
    """The rejection an ok:false body states as keys: (field, reason,
    allowed), or None when the body names no rejected field."""
    if not isinstance(body, dict) or 'rejected_field' not in body:
        return None
    return (body.get('rejected_field'), body.get('rejection_reason'),
            body.get('allowed_values'))


def _corrected(rejection, capability_id, tried):
    """The correction a stated rejection names: (field, value) -- the
    first allowed value for NOT_ALLOWED, the product's own model sample
    for MISSING_REQUIRED -- or None when it names none or the same
    (field, value) was already tried (``tried`` is updated)."""
    field, reason, allowed = rejection
    if not isinstance(field, str) or not field:
        return None
    if reason == 'not_allowed' and isinstance(allowed, list) and allowed:
        value = allowed[0]
    elif reason == 'missing_required':
        value = _field_sample(capability_id, field)
        if value in (None, ''):
            return None
    else:
        return None
    key = (field, repr(value))
    if key in tried:
        return None
    tried.add(key)
    return field, value


def _post_accepting(path, payload, headers, capability_id=None):
    """POST the completed payload; when the product refuses a field AS
    DATA, adopt the value its own model declares and retry. Returns
    (response, corrections). Each (field, value) is tried at most once,
    so the loop converges or stops. A refusal that is not a field
    rejection (a 503 placeholder refusal, a 401) is returned as is."""
    payload = _sample_payload_for(capability_id, payload)
    corrections = []
    tried = set()
    resp = client.post(path, json=payload, headers=headers)
    for _ in range(len(payload) + 2):
        failed = resp.status_code not in _ACCEPT_STATUSES
        if not failed:
            try:
                failed = resp.json().get(_OK_KEY) is False
            except Exception:
                failed = False
        if not failed:
            break
        rejection = _rejection(resp)
        if rejection is None:
            break
        correction = _corrected(rejection, capability_id, tried)
        if correction is None:
            break
        field, value = correction
        corrections.append(
            str(field) + '=' + repr(payload.get(field)) + '->' + repr(value)
        )
        payload[field] = value
        resp = client.post(path, json=payload, headers=headers)
    if _still_failed(resp):
        _record_capability_failure(capability_id)
    return resp, corrections


def _still_failed(resp):
    if resp.status_code not in _ACCEPT_STATUSES:
        return True
    try:
        return resp.json().get(_OK_KEY) is False
    except Exception:
        return False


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


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == 'ok'
    assert body["ok"] is True
    names = {item["name"] for item in body["checks"]}
    assert set(['process', 'persistent_disk', 'database', 'migrations']) <= names
    assert all(item["ok"] for item in body["checks"])


def test_kernel_jobs_roster():
    """GET /v1/jobs publishes every kernel JD; distinctive routes answer."""
    resp = client.get("/v1/jobs", headers=AUTH)
    assert resp.status_code == 200
    jobs = resp.json()["jobs"]
    by_kernel = {j["kernel"]: j for j in jobs}
    assert set(by_kernel) == set(['CLONER', 'COLLECTOR', 'STORE_MANAGER', 'TESTER', 'WRITER'])
    assert by_kernel['COLLECTOR']["title"] == 'Binding surveyor'
    assert by_kernel['CLONER']["title"] == 'Block stocker'
    assert by_kernel['WRITER']["title"] == 'Platform manufacturer'
    assert by_kernel['TESTER']["title"] == 'Acceptance inspector'
    assert by_kernel['STORE_MANAGER']["title"] == 'Store registrar'
    for job in jobs:
        assert job["mandate"] and job["http_routes"] and job["agent"]
    catalog = client.get("/v1/catalog", headers=AUTH)
    assert catalog.status_code == 200
    assert catalog.json()["kernel"] == 'COLLECTOR'
    inventory = client.get("/v1/inventory", headers=AUTH)
    assert inventory.status_code == 200
    assert inventory.json()["kernel"] == 'CLONER'
    assert "lock" in inventory.json()
    caps_resp = client.get("/v1/capabilities", headers=AUTH)
    assert caps_resp.status_code == 200
    assert isinstance(caps_resp.json()["items"], list)
    gates = client.get("/v1/gates", headers=AUTH)
    assert gates.status_code == 200
    assert gates.json()["kernel"] == 'TESTER'
    assert gates.json()["runs_over_http"] is False
    prov = client.get("/v1/provenance", headers=AUTH)
    assert prov.status_code == 200
    assert prov.json()["kernel"] == 'STORE_MANAGER'


def test_every_capability_route_answers():
    """Code-phase: each capability POST answers HTTP 200 JSON.
    Store ok: False is allowed here — acceptance is the pilot test."""
    failures = []
    payload = {}
    resp, _corr = _post_accepting("/v1/program_kernel_track_schema", payload, AUTH, 'program_kernel_track_schema')
    if resp.status_code not in (200,):
        failures.append('program_kernel_track_schema: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('program_kernel_track_schema: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('program_kernel_track_schema: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('program_kernel_track_schema: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/program_kernel_track_schema", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('program_kernel_track_schema list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/session_calendar", payload, AUTH, 'session_calendar')
    if resp.status_code not in (200,):
        failures.append('session_calendar: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('session_calendar: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('session_calendar: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('session_calendar: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/session_calendar", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('session_calendar list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/rubric_grading", payload, AUTH, 'rubric_grading')
    if resp.status_code not in (200,):
        failures.append('rubric_grading: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('rubric_grading: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('rubric_grading: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('rubric_grading: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/rubric_grading", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('rubric_grading list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/faculty_modes_session_prompts", payload, AUTH, 'faculty_modes_session_prompts')
    if resp.status_code not in (200,):
        failures.append('faculty_modes_session_prompts: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('faculty_modes_session_prompts: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('faculty_modes_session_prompts: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('faculty_modes_session_prompts: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/faculty_modes_session_prompts", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('faculty_modes_session_prompts list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/domain_packs_coo_ceo", payload, AUTH, 'domain_packs_coo_ceo')
    if resp.status_code not in (200,):
        failures.append('domain_packs_coo_ceo: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('domain_packs_coo_ceo: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('domain_packs_coo_ceo: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('domain_packs_coo_ceo: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/domain_packs_coo_ceo", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('domain_packs_coo_ceo list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/single_file_tool_generator_lint", payload, AUTH, 'single_file_tool_generator_lint')
    if resp.status_code not in (200,):
        failures.append('single_file_tool_generator_lint: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('single_file_tool_generator_lint: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('single_file_tool_generator_lint: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('single_file_tool_generator_lint: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/single_file_tool_generator_lint", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('single_file_tool_generator_lint list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/export_backup_restore", payload, AUTH, 'export_backup_restore')
    if resp.status_code not in (200,):
        failures.append('export_backup_restore: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('export_backup_restore: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('export_backup_restore: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('export_backup_restore: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/export_backup_restore", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('export_backup_restore list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/proof_no_hardwiring", payload, AUTH, 'proof_no_hardwiring')
    if resp.status_code not in (200,):
        failures.append('proof_no_hardwiring: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('proof_no_hardwiring: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('proof_no_hardwiring: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('proof_no_hardwiring: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/proof_no_hardwiring", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('proof_no_hardwiring list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/audit", payload, AUTH, 'audit')
    if resp.status_code not in (200,):
        failures.append('audit: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('audit: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('audit: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('audit: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/audit", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('audit list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/auth", payload, AUTH, 'auth')
    if resp.status_code not in (200,):
        failures.append('auth: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('auth: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('auth: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('auth: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/auth", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('auth list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/code", payload, AUTH, 'code')
    if resp.status_code not in (200,):
        failures.append('code: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('code: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('code: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('code: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/code", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('code list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/education_v2", payload, AUTH, 'education_v2')
    if resp.status_code not in (200,):
        failures.append('education_v2: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('education_v2: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('education_v2: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('education_v2: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/education_v2", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('education_v2 list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/email", payload, AUTH, 'email')
    if resp.status_code not in (200,):
        failures.append('email: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('email: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('email: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('email: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/email", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('email list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/google_drive", payload, AUTH, 'google_drive')
    if resp.status_code not in (200,):
        failures.append('google_drive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('google_drive: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('google_drive: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('google_drive: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/google_drive", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('google_drive list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/image", payload, AUTH, 'image')
    if resp.status_code not in (200,):
        failures.append('image: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('image: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('image: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('image: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/image", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('image list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/microsoft_365", payload, AUTH, 'microsoft_365')
    if resp.status_code not in (200,):
        failures.append('microsoft_365: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('microsoft_365: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('microsoft_365: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('microsoft_365: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/microsoft_365", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('microsoft_365 list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/ocr", payload, AUTH, 'ocr')
    if resp.status_code not in (200,):
        failures.append('ocr: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('ocr: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('ocr: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('ocr: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/ocr", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('ocr list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/onedrive", payload, AUTH, 'onedrive')
    if resp.status_code not in (200,):
        failures.append('onedrive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('onedrive: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('onedrive: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('onedrive: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/onedrive", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('onedrive list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/pdf", payload, AUTH, 'pdf')
    if resp.status_code not in (200,):
        failures.append('pdf: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('pdf: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('pdf: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('pdf: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/pdf", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('pdf list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/program_engine", payload, AUTH, 'program_engine')
    if resp.status_code not in (200,):
        failures.append('program_engine: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('program_engine: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('program_engine: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('program_engine: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/program_engine", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('program_engine list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/storage", payload, AUTH, 'storage')
    if resp.status_code not in (200,):
        failures.append('storage: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('storage: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('storage: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('storage: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/storage", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('storage list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/team", payload, AUTH, 'team')
    if resp.status_code not in (200,):
        failures.append('team: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('team: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('team: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('team: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/team", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('team list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/validation", payload, AUTH, 'validation')
    if resp.status_code not in (200,):
        failures.append('validation: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('validation: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('validation: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('validation: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/validation", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('validation list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/version", payload, AUTH, 'version')
    if resp.status_code not in (200,):
        failures.append('version: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('version: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('version: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('version: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/version", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('version list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/web", payload, AUTH, 'web')
    if resp.status_code not in (200,):
        failures.append('web: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('web: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('web: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('web: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/web", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('web list: HTTP ' + str(listed.status_code))

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {}
    resp, _corr = _post_accepting("/v1/program_kernel_track_schema", payload, AUTH, 'program_kernel_track_schema')
    if resp.status_code not in (200,):
        failures.append('program_kernel_track_schema: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('program_kernel_track_schema rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/program_kernel_track_schema", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('program_kernel_track_schema list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('program_kernel_track_schema list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('program_kernel_track_schema accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/program_kernel_track_schema/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('program_kernel_track_schema get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/program_kernel_track_schema/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('program_kernel_track_schema missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/session_calendar", payload, AUTH, 'session_calendar')
    if resp.status_code not in (200,):
        failures.append('session_calendar: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('session_calendar rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/session_calendar", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('session_calendar list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('session_calendar list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('session_calendar accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/session_calendar/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('session_calendar get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/session_calendar/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('session_calendar missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/rubric_grading", payload, AUTH, 'rubric_grading')
    if resp.status_code not in (200,):
        failures.append('rubric_grading: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('rubric_grading rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/rubric_grading", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('rubric_grading list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('rubric_grading list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('rubric_grading accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/rubric_grading/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('rubric_grading get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/rubric_grading/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('rubric_grading missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/faculty_modes_session_prompts", payload, AUTH, 'faculty_modes_session_prompts')
    if resp.status_code not in (200,):
        failures.append('faculty_modes_session_prompts: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('faculty_modes_session_prompts rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/faculty_modes_session_prompts", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('faculty_modes_session_prompts list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('faculty_modes_session_prompts list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('faculty_modes_session_prompts accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/faculty_modes_session_prompts/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('faculty_modes_session_prompts get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/faculty_modes_session_prompts/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('faculty_modes_session_prompts missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/domain_packs_coo_ceo", payload, AUTH, 'domain_packs_coo_ceo')
    if resp.status_code not in (200,):
        failures.append('domain_packs_coo_ceo: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('domain_packs_coo_ceo rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/domain_packs_coo_ceo", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('domain_packs_coo_ceo list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('domain_packs_coo_ceo list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('domain_packs_coo_ceo accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/domain_packs_coo_ceo/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('domain_packs_coo_ceo get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/domain_packs_coo_ceo/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('domain_packs_coo_ceo missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/single_file_tool_generator_lint", payload, AUTH, 'single_file_tool_generator_lint')
    if resp.status_code not in (200,):
        failures.append('single_file_tool_generator_lint: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('single_file_tool_generator_lint rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/single_file_tool_generator_lint", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('single_file_tool_generator_lint list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('single_file_tool_generator_lint list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('single_file_tool_generator_lint accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/single_file_tool_generator_lint/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('single_file_tool_generator_lint get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/single_file_tool_generator_lint/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('single_file_tool_generator_lint missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/export_backup_restore", payload, AUTH, 'export_backup_restore')
    if resp.status_code not in (200,):
        failures.append('export_backup_restore: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('export_backup_restore rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/export_backup_restore", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('export_backup_restore list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('export_backup_restore list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('export_backup_restore accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/export_backup_restore/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('export_backup_restore get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/export_backup_restore/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('export_backup_restore missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/proof_no_hardwiring", payload, AUTH, 'proof_no_hardwiring')
    if resp.status_code not in (200,):
        failures.append('proof_no_hardwiring: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('proof_no_hardwiring rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/proof_no_hardwiring", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('proof_no_hardwiring list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('proof_no_hardwiring list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('proof_no_hardwiring accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/proof_no_hardwiring/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('proof_no_hardwiring get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/proof_no_hardwiring/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('proof_no_hardwiring missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/audit", payload, AUTH, 'audit')
    if resp.status_code not in (200,):
        failures.append('audit: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('audit rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/audit", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('audit list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('audit list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('audit accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/audit/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('audit get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/audit/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('audit missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/auth", payload, AUTH, 'auth')
    if resp.status_code not in (200,):
        failures.append('auth: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('auth rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/auth", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('auth list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('auth list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('auth accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/auth/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('auth get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/auth/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('auth missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/code", payload, AUTH, 'code')
    if resp.status_code not in (200,):
        failures.append('code: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('code rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/code", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('code list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('code list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('code accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/code/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('code get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/code/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('code missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/education_v2", payload, AUTH, 'education_v2')
    if resp.status_code not in (200,):
        failures.append('education_v2: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('education_v2 rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/education_v2", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('education_v2 list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('education_v2 list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('education_v2 accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/education_v2/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('education_v2 get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/education_v2/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('education_v2 missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/email", payload, AUTH, 'email')
    if resp.status_code not in (200,):
        failures.append('email: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('email rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/email", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('email list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('email list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('email accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/email/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('email get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/email/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('email missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/google_drive", payload, AUTH, 'google_drive')
    if resp.status_code not in (200,):
        failures.append('google_drive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('google_drive rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/google_drive", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('google_drive list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('google_drive list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('google_drive accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/google_drive/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('google_drive get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/google_drive/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('google_drive missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/image", payload, AUTH, 'image')
    if resp.status_code not in (200,):
        failures.append('image: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('image rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/image", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('image list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('image list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('image accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/image/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('image get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/image/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('image missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/microsoft_365", payload, AUTH, 'microsoft_365')
    if resp.status_code not in (200,):
        failures.append('microsoft_365: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('microsoft_365 rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/microsoft_365", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('microsoft_365 list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('microsoft_365 list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('microsoft_365 accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/microsoft_365/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('microsoft_365 get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/microsoft_365/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('microsoft_365 missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/ocr", payload, AUTH, 'ocr')
    if resp.status_code not in (200,):
        failures.append('ocr: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('ocr rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/ocr", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('ocr list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('ocr list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('ocr accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/ocr/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('ocr get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/ocr/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('ocr missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/onedrive", payload, AUTH, 'onedrive')
    if resp.status_code not in (200,):
        failures.append('onedrive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('onedrive rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/onedrive", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('onedrive list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('onedrive list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('onedrive accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/onedrive/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('onedrive get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/onedrive/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('onedrive missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/pdf", payload, AUTH, 'pdf')
    if resp.status_code not in (200,):
        failures.append('pdf: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('pdf rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/pdf", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('pdf list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('pdf list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('pdf accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/pdf/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('pdf get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/pdf/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('pdf missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/program_engine", payload, AUTH, 'program_engine')
    if resp.status_code not in (200,):
        failures.append('program_engine: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('program_engine rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/program_engine", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('program_engine list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('program_engine list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('program_engine accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/program_engine/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('program_engine get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/program_engine/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('program_engine missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/storage", payload, AUTH, 'storage')
    if resp.status_code not in (200,):
        failures.append('storage: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('storage rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/storage", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('storage list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('storage list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('storage accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/storage/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('storage get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/storage/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('storage missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/team", payload, AUTH, 'team')
    if resp.status_code not in (200,):
        failures.append('team: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('team rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/team", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('team list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('team list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('team accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/team/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('team get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/team/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('team missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/validation", payload, AUTH, 'validation')
    if resp.status_code not in (200,):
        failures.append('validation: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('validation rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/validation", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('validation list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('validation list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('validation accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/validation/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('validation get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/validation/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('validation missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/version", payload, AUTH, 'version')
    if resp.status_code not in (200,):
        failures.append('version: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('version rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/version", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('version list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('version list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('version accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/version/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('version get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/version/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('version missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/web", payload, AUTH, 'web')
    if resp.status_code not in (200,):
        failures.append('web: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('web rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/web", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('web list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('web list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('web accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/web/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('web get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/web/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('web missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    assert not failures, "; ".join(failures)
