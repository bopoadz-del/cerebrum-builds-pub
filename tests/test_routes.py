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
    payload = {'name': 'sample', 'site_address': 'sample', 'suburb': 'sample', 'client': 'sample', 'start_date': '2026-09-03', 'stage': 'planning'}
    resp, _corr = _post_accepting("/v1/project_site_register", payload, AUTH, 'project_site_register')
    if resp.status_code not in (200,):
        failures.append('project_site_register: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('project_site_register: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('project_site_register: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('project_site_register: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/project_site_register", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('project_site_register list: HTTP ' + str(listed.status_code))

    payload = {'description': 'sample', 'trade': 'civil', 'level_or_grid': 'sample', 'priority': 'low', 'assignee': 'sample', 'photo': 'sample', 'status': 'open', 'close_out_note': 'sample', 'project': 'sample'}
    resp, _corr = _post_accepting("/v1/defects_site_qa_log", payload, AUTH, 'defects_site_qa_log')
    if resp.status_code not in (200,):
        failures.append('defects_site_qa_log: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('defects_site_qa_log: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('defects_site_qa_log: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('defects_site_qa_log: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/defects_site_qa_log", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('defects_site_qa_log list: HTTP ' + str(listed.status_code))

    payload = {'question': 'sample', 'project': 'sample', 'documents': 'sample', 'answer': 'sample', 'source_document': 'sample', 'source_page': 1, 'refused': True}
    resp, _corr = _post_accepting("/v1/document_qa_grounded", payload, AUTH, 'document_qa_grounded')
    if resp.status_code not in (200,):
        failures.append('document_qa_grounded: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('document_qa_grounded: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('document_qa_grounded: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('document_qa_grounded: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/document_qa_grounded", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('document_qa_grounded list: HTTP ' + str(listed.status_code))

    payload = {'email': 'guest@example.com', 'password': 'sample', 'role': 'site_supervisor', 'organisation': 'sample', 'mode': 'create_account', 'password_hash': 'sample', 'salt': 'sample'}
    resp, _corr = _post_accepting("/v1/team_accounts_login", payload, AUTH, 'team_accounts_login')
    if resp.status_code not in (200,):
        failures.append('team_accounts_login: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('team_accounts_login: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('team_accounts_login: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('team_accounts_login: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/team_accounts_login", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('team_accounts_login list: HTTP ' + str(listed.status_code))

    payload = {'actor': 'sample', 'action': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'}
    resp, _corr = _post_accepting("/v1/change_audit_trail", payload, AUTH, 'change_audit_trail')
    if resp.status_code not in (200,):
        failures.append('change_audit_trail: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('change_audit_trail: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('change_audit_trail: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('change_audit_trail: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/change_audit_trail", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('change_audit_trail list: HTTP ' + str(listed.status_code))

    payload = {'filename': 'sample', 'content': 'sample', 'content_type': 'sample', 'purpose': 'sample', 'file_id': 'sample'}
    resp, _corr = _post_accepting("/v1/upload_file_storage", payload, AUTH, 'upload_file_storage')
    if resp.status_code not in (200,):
        failures.append('upload_file_storage: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('upload_file_storage: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('upload_file_storage: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('upload_file_storage: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/upload_file_storage", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('upload_file_storage list: HTTP ' + str(listed.status_code))

    payload = {'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'channel': 'email'}
    resp, _corr = _post_accepting("/v1/simple_site_alerts", payload, AUTH, 'simple_site_alerts')
    if resp.status_code not in (200,):
        failures.append('simple_site_alerts: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('simple_site_alerts: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('simple_site_alerts: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('simple_site_alerts: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/simple_site_alerts", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('simple_site_alerts list: HTTP ' + str(listed.status_code))

    payload = {'account_id': 'sample', 'metric': 'sample', 'quantity': 1, 'plan': 'sample'}
    resp, _corr = _post_accepting("/v1/billing", payload, AUTH, 'billing')
    if resp.status_code not in (200,):
        failures.append('billing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('billing: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('billing: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('billing: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/billing", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('billing list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/bim", payload, AUTH, 'bim')
    if resp.status_code not in (200,):
        failures.append('bim: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('bim: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('bim: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('bim: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/bim", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('bim list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/bim_extractor", payload, AUTH, 'bim_extractor')
    if resp.status_code not in (200,):
        failures.append('bim_extractor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('bim_extractor: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('bim_extractor: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('bim_extractor: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/bim_extractor", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('bim_extractor list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/boq_processor", payload, AUTH, 'boq_processor')
    if resp.status_code not in (200,):
        failures.append('boq_processor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('boq_processor: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('boq_processor: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('boq_processor: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/boq_processor", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('boq_processor list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction", payload, AUTH, 'construction')
    if resp.status_code not in (200,):
        failures.append('construction: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('construction: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('construction: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('construction: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/construction", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('construction list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction_advisor", payload, AUTH, 'construction_advisor')
    if resp.status_code not in (200,):
        failures.append('construction_advisor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('construction_advisor: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('construction_advisor: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('construction_advisor: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/construction_advisor", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('construction_advisor list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction_v2", payload, AUTH, 'construction_v2')
    if resp.status_code not in (200,):
        failures.append('construction_v2: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('construction_v2: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('construction_v2: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('construction_v2: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/construction_v2", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('construction_v2 list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/dashboard", payload, AUTH, 'dashboard')
    if resp.status_code not in (200,):
        failures.append('dashboard: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('dashboard: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('dashboard: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('dashboard: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/dashboard", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('dashboard list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/drawing_qto", payload, AUTH, 'drawing_qto')
    if resp.status_code not in (200,):
        failures.append('drawing_qto: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('drawing_qto: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('drawing_qto: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('drawing_qto: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/drawing_qto", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('drawing_qto list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/formula_executor", payload, AUTH, 'formula_executor')
    if resp.status_code not in (200,):
        failures.append('formula_executor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('formula_executor: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('formula_executor: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('formula_executor: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/formula_executor", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('formula_executor list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/historical_benchmark", payload, AUTH, 'historical_benchmark')
    if resp.status_code not in (200,):
        failures.append('historical_benchmark: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('historical_benchmark: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('historical_benchmark: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('historical_benchmark: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/historical_benchmark", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('historical_benchmark list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/jetson_gateway", payload, AUTH, 'jetson_gateway')
    if resp.status_code not in (200,):
        failures.append('jetson_gateway: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('jetson_gateway: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('jetson_gateway: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('jetson_gateway: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/jetson_gateway", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('jetson_gateway list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/learning_engine", payload, AUTH, 'learning_engine')
    if resp.status_code not in (200,):
        failures.append('learning_engine: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('learning_engine: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('learning_engine: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('learning_engine: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/learning_engine", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('learning_engine list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/primavera_parser", payload, AUTH, 'primavera_parser')
    if resp.status_code not in (200,):
        failures.append('primavera_parser: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('primavera_parser: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('primavera_parser: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('primavera_parser: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/primavera_parser", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('primavera_parser list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/project_reasoner", payload, AUTH, 'project_reasoner')
    if resp.status_code not in (200,):
        failures.append('project_reasoner: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('project_reasoner: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('project_reasoner: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('project_reasoner: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/project_reasoner", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('project_reasoner list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/recommendation_template", payload, AUTH, 'recommendation_template')
    if resp.status_code not in (200,):
        failures.append('recommendation_template: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('recommendation_template: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('recommendation_template: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('recommendation_template: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/recommendation_template", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('recommendation_template list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/smart_orchestrator", payload, AUTH, 'smart_orchestrator')
    if resp.status_code not in (200,):
        failures.append('smart_orchestrator: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('smart_orchestrator: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('smart_orchestrator: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('smart_orchestrator: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/smart_orchestrator", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('smart_orchestrator list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/spec_analyzer", payload, AUTH, 'spec_analyzer')
    if resp.status_code not in (200,):
        failures.append('spec_analyzer: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('spec_analyzer: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('spec_analyzer: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('spec_analyzer: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/spec_analyzer", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('spec_analyzer list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/sympy_reasoning", payload, AUTH, 'sympy_reasoning')
    if resp.status_code not in (200,):
        failures.append('sympy_reasoning: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('sympy_reasoning: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('sympy_reasoning: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('sympy_reasoning: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/sympy_reasoning", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('sympy_reasoning list: HTTP ' + str(listed.status_code))

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/local_drive", payload, AUTH, 'local_drive')
    if resp.status_code not in (200,):
        failures.append('local_drive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('local_drive: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('local_drive: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('local_drive: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/local_drive", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('local_drive list: HTTP ' + str(listed.status_code))

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {'name': 'sample', 'site_address': 'sample', 'suburb': 'sample', 'client': 'sample', 'start_date': '2026-09-03', 'stage': 'planning'}
    resp, _corr = _post_accepting("/v1/project_site_register", payload, AUTH, 'project_site_register')
    if resp.status_code not in (200,):
        failures.append('project_site_register: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('project_site_register rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/project_site_register", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('project_site_register list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('project_site_register list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('project_site_register accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/project_site_register/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('project_site_register get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/project_site_register/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('project_site_register missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'description': 'sample', 'trade': 'civil', 'level_or_grid': 'sample', 'priority': 'low', 'assignee': 'sample', 'photo': 'sample', 'status': 'open', 'close_out_note': 'sample', 'project': 'sample'}
    resp, _corr = _post_accepting("/v1/defects_site_qa_log", payload, AUTH, 'defects_site_qa_log')
    if resp.status_code not in (200,):
        failures.append('defects_site_qa_log: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('defects_site_qa_log rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/defects_site_qa_log", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('defects_site_qa_log list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('defects_site_qa_log list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('defects_site_qa_log accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/defects_site_qa_log/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('defects_site_qa_log get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/defects_site_qa_log/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('defects_site_qa_log missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'question': 'sample', 'project': 'sample', 'documents': 'sample', 'answer': 'sample', 'source_document': 'sample', 'source_page': 1, 'refused': True}
    resp, _corr = _post_accepting("/v1/document_qa_grounded", payload, AUTH, 'document_qa_grounded')
    if resp.status_code not in (200,):
        failures.append('document_qa_grounded: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('document_qa_grounded rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/document_qa_grounded", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('document_qa_grounded list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('document_qa_grounded list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('document_qa_grounded accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/document_qa_grounded/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('document_qa_grounded get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/document_qa_grounded/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('document_qa_grounded missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'email': 'guest@example.com', 'password': 'sample', 'role': 'site_supervisor', 'organisation': 'sample', 'mode': 'create_account', 'password_hash': 'sample', 'salt': 'sample'}
    resp, _corr = _post_accepting("/v1/team_accounts_login", payload, AUTH, 'team_accounts_login')
    if resp.status_code not in (200,):
        failures.append('team_accounts_login: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('team_accounts_login rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/team_accounts_login", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('team_accounts_login list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('team_accounts_login list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('team_accounts_login accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/team_accounts_login/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('team_accounts_login get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/team_accounts_login/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('team_accounts_login missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'actor': 'sample', 'action': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'}
    resp, _corr = _post_accepting("/v1/change_audit_trail", payload, AUTH, 'change_audit_trail')
    if resp.status_code not in (200,):
        failures.append('change_audit_trail: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('change_audit_trail rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/change_audit_trail", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('change_audit_trail list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('change_audit_trail list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('change_audit_trail accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/change_audit_trail/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('change_audit_trail get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/change_audit_trail/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('change_audit_trail missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'filename': 'sample', 'content': 'sample', 'content_type': 'sample', 'purpose': 'sample', 'file_id': 'sample'}
    resp, _corr = _post_accepting("/v1/upload_file_storage", payload, AUTH, 'upload_file_storage')
    if resp.status_code not in (200,):
        failures.append('upload_file_storage: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('upload_file_storage rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/upload_file_storage", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('upload_file_storage list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('upload_file_storage list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('upload_file_storage accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/upload_file_storage/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('upload_file_storage get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/upload_file_storage/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('upload_file_storage missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'channel': 'email'}
    resp, _corr = _post_accepting("/v1/simple_site_alerts", payload, AUTH, 'simple_site_alerts')
    if resp.status_code not in (200,):
        failures.append('simple_site_alerts: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('simple_site_alerts rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/simple_site_alerts", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('simple_site_alerts list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('simple_site_alerts list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('simple_site_alerts accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/simple_site_alerts/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('simple_site_alerts get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/simple_site_alerts/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('simple_site_alerts missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'account_id': 'sample', 'metric': 'sample', 'quantity': 1, 'plan': 'sample'}
    resp, _corr = _post_accepting("/v1/billing", payload, AUTH, 'billing')
    if resp.status_code not in (200,):
        failures.append('billing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('billing rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/billing", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('billing list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('billing list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('billing accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/billing/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('billing get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/billing/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('billing missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/bim", payload, AUTH, 'bim')
    if resp.status_code not in (200,):
        failures.append('bim: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('bim rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/bim", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('bim list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('bim list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('bim accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/bim/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('bim get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/bim/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('bim missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/bim_extractor", payload, AUTH, 'bim_extractor')
    if resp.status_code not in (200,):
        failures.append('bim_extractor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('bim_extractor rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/bim_extractor", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('bim_extractor list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('bim_extractor list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('bim_extractor accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/bim_extractor/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('bim_extractor get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/bim_extractor/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('bim_extractor missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/boq_processor", payload, AUTH, 'boq_processor')
    if resp.status_code not in (200,):
        failures.append('boq_processor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('boq_processor rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/boq_processor", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('boq_processor list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('boq_processor list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('boq_processor accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/boq_processor/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('boq_processor get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/boq_processor/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('boq_processor missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction", payload, AUTH, 'construction')
    if resp.status_code not in (200,):
        failures.append('construction: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('construction rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/construction", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('construction list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('construction list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('construction accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/construction/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('construction get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/construction/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('construction missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction_advisor", payload, AUTH, 'construction_advisor')
    if resp.status_code not in (200,):
        failures.append('construction_advisor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('construction_advisor rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/construction_advisor", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('construction_advisor list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('construction_advisor list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('construction_advisor accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/construction_advisor/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('construction_advisor get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/construction_advisor/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('construction_advisor missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/construction_v2", payload, AUTH, 'construction_v2')
    if resp.status_code not in (200,):
        failures.append('construction_v2: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('construction_v2 rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/construction_v2", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('construction_v2 list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('construction_v2 list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('construction_v2 accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/construction_v2/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('construction_v2 get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/construction_v2/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('construction_v2 missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/dashboard", payload, AUTH, 'dashboard')
    if resp.status_code not in (200,):
        failures.append('dashboard: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('dashboard rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/dashboard", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('dashboard list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('dashboard list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('dashboard accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/dashboard/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('dashboard get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/dashboard/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('dashboard missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/drawing_qto", payload, AUTH, 'drawing_qto')
    if resp.status_code not in (200,):
        failures.append('drawing_qto: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('drawing_qto rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/drawing_qto", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('drawing_qto list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('drawing_qto list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('drawing_qto accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/drawing_qto/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('drawing_qto get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/drawing_qto/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('drawing_qto missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/formula_executor", payload, AUTH, 'formula_executor')
    if resp.status_code not in (200,):
        failures.append('formula_executor: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('formula_executor rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/formula_executor", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('formula_executor list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('formula_executor list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('formula_executor accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/formula_executor/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('formula_executor get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/formula_executor/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('formula_executor missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/historical_benchmark", payload, AUTH, 'historical_benchmark')
    if resp.status_code not in (200,):
        failures.append('historical_benchmark: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('historical_benchmark rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/historical_benchmark", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('historical_benchmark list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('historical_benchmark list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('historical_benchmark accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/historical_benchmark/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('historical_benchmark get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/historical_benchmark/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('historical_benchmark missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/jetson_gateway", payload, AUTH, 'jetson_gateway')
    if resp.status_code not in (200,):
        failures.append('jetson_gateway: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('jetson_gateway rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/jetson_gateway", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('jetson_gateway list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('jetson_gateway list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('jetson_gateway accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/jetson_gateway/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('jetson_gateway get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/jetson_gateway/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('jetson_gateway missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/learning_engine", payload, AUTH, 'learning_engine')
    if resp.status_code not in (200,):
        failures.append('learning_engine: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('learning_engine rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/learning_engine", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('learning_engine list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('learning_engine list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('learning_engine accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/learning_engine/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('learning_engine get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/learning_engine/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('learning_engine missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/primavera_parser", payload, AUTH, 'primavera_parser')
    if resp.status_code not in (200,):
        failures.append('primavera_parser: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('primavera_parser rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/primavera_parser", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('primavera_parser list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('primavera_parser list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('primavera_parser accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/primavera_parser/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('primavera_parser get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/primavera_parser/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('primavera_parser missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/project_reasoner", payload, AUTH, 'project_reasoner')
    if resp.status_code not in (200,):
        failures.append('project_reasoner: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('project_reasoner rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/project_reasoner", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('project_reasoner list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('project_reasoner list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('project_reasoner accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/project_reasoner/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('project_reasoner get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/project_reasoner/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('project_reasoner missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/recommendation_template", payload, AUTH, 'recommendation_template')
    if resp.status_code not in (200,):
        failures.append('recommendation_template: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('recommendation_template rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/recommendation_template", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('recommendation_template list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('recommendation_template list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('recommendation_template accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/recommendation_template/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('recommendation_template get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/recommendation_template/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('recommendation_template missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/smart_orchestrator", payload, AUTH, 'smart_orchestrator')
    if resp.status_code not in (200,):
        failures.append('smart_orchestrator: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('smart_orchestrator rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/smart_orchestrator", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('smart_orchestrator list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('smart_orchestrator list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('smart_orchestrator accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/smart_orchestrator/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('smart_orchestrator get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/smart_orchestrator/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('smart_orchestrator missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/spec_analyzer", payload, AUTH, 'spec_analyzer')
    if resp.status_code not in (200,):
        failures.append('spec_analyzer: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('spec_analyzer rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/spec_analyzer", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('spec_analyzer list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('spec_analyzer list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('spec_analyzer accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/spec_analyzer/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('spec_analyzer get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/spec_analyzer/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('spec_analyzer missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/sympy_reasoning", payload, AUTH, 'sympy_reasoning')
    if resp.status_code not in (200,):
        failures.append('sympy_reasoning: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('sympy_reasoning rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/sympy_reasoning", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('sympy_reasoning list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('sympy_reasoning list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('sympy_reasoning accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/sympy_reasoning/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('sympy_reasoning get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/sympy_reasoning/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('sympy_reasoning missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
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

    payload = {'title': 'sample', 'description': 'sample', 'reference': 'sample', 'input': 'sample'}
    resp, _corr = _post_accepting("/v1/local_drive", payload, AUTH, 'local_drive')
    if resp.status_code not in (200,):
        failures.append('local_drive: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('local_drive rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/local_drive", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('local_drive list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('local_drive list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('local_drive accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/local_drive/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('local_drive get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/local_drive/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('local_drive missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    assert not failures, "; ".join(failures)
