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
    resp, _corr = _post_accepting("/v1/payment_certificate_lifecycle", payload, AUTH, 'payment_certificate_lifecycle')
    if resp.status_code not in (200,):
        failures.append('payment_certificate_lifecycle: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('payment_certificate_lifecycle: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('payment_certificate_lifecycle: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('payment_certificate_lifecycle: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/payment_certificate_lifecycle", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('payment_certificate_lifecycle list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/retention_auto_calculation", payload, AUTH, 'retention_auto_calculation')
    if resp.status_code not in (200,):
        failures.append('retention_auto_calculation: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('retention_auto_calculation: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('retention_auto_calculation: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('retention_auto_calculation: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/retention_auto_calculation", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('retention_auto_calculation list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/delay_damages_accrual", payload, AUTH, 'delay_damages_accrual')
    if resp.status_code not in (200,):
        failures.append('delay_damages_accrual: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('delay_damages_accrual: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('delay_damages_accrual: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('delay_damages_accrual: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/delay_damages_accrual", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('delay_damages_accrual list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/client_reviewer_signoff_routing", payload, AUTH, 'client_reviewer_signoff_routing')
    if resp.status_code not in (200,):
        failures.append('client_reviewer_signoff_routing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('client_reviewer_signoff_routing: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('client_reviewer_signoff_routing: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('client_reviewer_signoff_routing: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/client_reviewer_signoff_routing", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('client_reviewer_signoff_routing list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/contract_commercial_settings", payload, AUTH, 'contract_commercial_settings')
    if resp.status_code not in (200,):
        failures.append('contract_commercial_settings: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contract_commercial_settings: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contract_commercial_settings: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contract_commercial_settings: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contract_commercial_settings", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contract_commercial_settings list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/role_based_permissions", payload, AUTH, 'role_based_permissions')
    if resp.status_code not in (200,):
        failures.append('role_based_permissions: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('role_based_permissions: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('role_based_permissions: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('role_based_permissions: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/role_based_permissions", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('role_based_permissions list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/certificate_audit_history", payload, AUTH, 'certificate_audit_history')
    if resp.status_code not in (200,):
        failures.append('certificate_audit_history: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('certificate_audit_history: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('certificate_audit_history: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('certificate_audit_history: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/certificate_audit_history", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('certificate_audit_history list: HTTP ' + str(listed.status_code))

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
    resp, _corr = _post_accepting("/v1/config", payload, AUTH, 'config')
    if resp.status_code not in (200,):
        failures.append('config: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('config: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('config: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('config: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/config", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('config list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/review", payload, AUTH, 'review')
    if resp.status_code not in (200,):
        failures.append('review: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('review: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('review: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('review: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/review", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('review list: HTTP ' + str(listed.status_code))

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
    resp, _corr = _post_accepting("/v1/workflow", payload, AUTH, 'workflow')
    if resp.status_code not in (200,):
        failures.append('workflow: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('workflow: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('workflow: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('workflow: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/workflow", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('workflow list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/notification", payload, AUTH, 'notification')
    if resp.status_code not in (200,):
        failures.append('notification: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('notification: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('notification: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('notification: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/notification", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('notification list: HTTP ' + str(listed.status_code))

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {}
    resp, _corr = _post_accepting("/v1/payment_certificate_lifecycle", payload, AUTH, 'payment_certificate_lifecycle')
    if resp.status_code not in (200,):
        failures.append('payment_certificate_lifecycle: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('payment_certificate_lifecycle rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/payment_certificate_lifecycle", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('payment_certificate_lifecycle list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('payment_certificate_lifecycle list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('payment_certificate_lifecycle accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/payment_certificate_lifecycle/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('payment_certificate_lifecycle get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/payment_certificate_lifecycle/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('payment_certificate_lifecycle missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/retention_auto_calculation", payload, AUTH, 'retention_auto_calculation')
    if resp.status_code not in (200,):
        failures.append('retention_auto_calculation: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('retention_auto_calculation rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/retention_auto_calculation", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('retention_auto_calculation list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('retention_auto_calculation list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('retention_auto_calculation accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/retention_auto_calculation/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('retention_auto_calculation get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/retention_auto_calculation/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('retention_auto_calculation missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/delay_damages_accrual", payload, AUTH, 'delay_damages_accrual')
    if resp.status_code not in (200,):
        failures.append('delay_damages_accrual: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('delay_damages_accrual rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/delay_damages_accrual", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('delay_damages_accrual list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('delay_damages_accrual list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('delay_damages_accrual accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/delay_damages_accrual/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('delay_damages_accrual get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/delay_damages_accrual/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('delay_damages_accrual missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/client_reviewer_signoff_routing", payload, AUTH, 'client_reviewer_signoff_routing')
    if resp.status_code not in (200,):
        failures.append('client_reviewer_signoff_routing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('client_reviewer_signoff_routing rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/client_reviewer_signoff_routing", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('client_reviewer_signoff_routing list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('client_reviewer_signoff_routing list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('client_reviewer_signoff_routing accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/client_reviewer_signoff_routing/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('client_reviewer_signoff_routing get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/client_reviewer_signoff_routing/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('client_reviewer_signoff_routing missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/contract_commercial_settings", payload, AUTH, 'contract_commercial_settings')
    if resp.status_code not in (200,):
        failures.append('contract_commercial_settings: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contract_commercial_settings rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contract_commercial_settings", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contract_commercial_settings list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contract_commercial_settings list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contract_commercial_settings accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contract_commercial_settings/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contract_commercial_settings get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contract_commercial_settings/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contract_commercial_settings missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/role_based_permissions", payload, AUTH, 'role_based_permissions')
    if resp.status_code not in (200,):
        failures.append('role_based_permissions: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('role_based_permissions rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/role_based_permissions", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('role_based_permissions list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('role_based_permissions list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('role_based_permissions accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/role_based_permissions/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('role_based_permissions get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/role_based_permissions/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('role_based_permissions missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/certificate_audit_history", payload, AUTH, 'certificate_audit_history')
    if resp.status_code not in (200,):
        failures.append('certificate_audit_history: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('certificate_audit_history rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/certificate_audit_history", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('certificate_audit_history list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('certificate_audit_history list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('certificate_audit_history accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/certificate_audit_history/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('certificate_audit_history get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/certificate_audit_history/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('certificate_audit_history missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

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
    resp, _corr = _post_accepting("/v1/config", payload, AUTH, 'config')
    if resp.status_code not in (200,):
        failures.append('config: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('config rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/config", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('config list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('config list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('config accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/config/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('config get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/config/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('config missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/review", payload, AUTH, 'review')
    if resp.status_code not in (200,):
        failures.append('review: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('review rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/review", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('review list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('review list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('review accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/review/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('review get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/review/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('review missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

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
    resp, _corr = _post_accepting("/v1/workflow", payload, AUTH, 'workflow')
    if resp.status_code not in (200,):
        failures.append('workflow: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('workflow rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/workflow", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('workflow list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('workflow list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('workflow accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/workflow/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('workflow get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/workflow/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('workflow missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/notification", payload, AUTH, 'notification')
    if resp.status_code not in (200,):
        failures.append('notification: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('notification rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/notification", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('notification list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('notification list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('notification accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/notification/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('notification get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/notification/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('notification missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    assert not failures, "; ".join(failures)
