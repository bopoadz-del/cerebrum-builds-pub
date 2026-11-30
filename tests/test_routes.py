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
    resp, _corr = _post_accepting("/v1/fleet_asset_register", payload, AUTH, 'fleet_asset_register')
    if resp.status_code not in (200,):
        failures.append('fleet_asset_register: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('fleet_asset_register: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('fleet_asset_register: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('fleet_asset_register: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/fleet_asset_register", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('fleet_asset_register list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/customer_site_records", payload, AUTH, 'customer_site_records')
    if resp.status_code not in (200,):
        failures.append('customer_site_records: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('customer_site_records: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('customer_site_records: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('customer_site_records: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/customer_site_records", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('customer_site_records list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/hire_agreements_booking", payload, AUTH, 'hire_agreements_booking')
    if resp.status_code not in (200,):
        failures.append('hire_agreements_booking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('hire_agreements_booking: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('hire_agreements_booking: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('hire_agreements_booking: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/hire_agreements_booking", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('hire_agreements_booking list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/rate_card_quoting", payload, AUTH, 'rate_card_quoting')
    if resp.status_code not in (200,):
        failures.append('rate_card_quoting: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('rate_card_quoting: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('rate_card_quoting: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('rate_card_quoting: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/rate_card_quoting", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('rate_card_quoting list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/hire_invoicing_and_receivables", payload, AUTH, 'hire_invoicing_and_receivables')
    if resp.status_code not in (200,):
        failures.append('hire_invoicing_and_receivables: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('hire_invoicing_and_receivables: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('hire_invoicing_and_receivables: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('hire_invoicing_and_receivables: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/hire_invoicing_and_receivables", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('hire_invoicing_and_receivables list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/delivery_pickup_scheduling", payload, AUTH, 'delivery_pickup_scheduling')
    if resp.status_code not in (200,):
        failures.append('delivery_pickup_scheduling: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('delivery_pickup_scheduling: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('delivery_pickup_scheduling: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('delivery_pickup_scheduling: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/delivery_pickup_scheduling", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('delivery_pickup_scheduling list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/maintenance_servicing", payload, AUTH, 'maintenance_servicing')
    if resp.status_code not in (200,):
        failures.append('maintenance_servicing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('maintenance_servicing: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('maintenance_servicing: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('maintenance_servicing: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/maintenance_servicing", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('maintenance_servicing list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/condition_damage_reporting", payload, AUTH, 'condition_damage_reporting')
    if resp.status_code not in (200,):
        failures.append('condition_damage_reporting: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('condition_damage_reporting: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('condition_damage_reporting: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('condition_damage_reporting: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/condition_damage_reporting", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('condition_damage_reporting list: HTTP ' + str(listed.status_code))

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

    payload = {}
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
    resp, _corr = _post_accepting("/v1/insurance", payload, AUTH, 'insurance')
    if resp.status_code not in (200,):
        failures.append('insurance: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('insurance: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('insurance: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('insurance: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/insurance", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('insurance list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/search", payload, AUTH, 'search')
    if resp.status_code not in (200,):
        failures.append('search: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('search: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('search: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('search: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/search", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('search list: HTTP ' + str(listed.status_code))

    payload = {}
    resp, _corr = _post_accepting("/v1/voice", payload, AUTH, 'voice')
    if resp.status_code not in (200,):
        failures.append('voice: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('voice: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('voice: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('voice: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/voice", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('voice list: HTTP ' + str(listed.status_code))

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {}
    resp, _corr = _post_accepting("/v1/fleet_asset_register", payload, AUTH, 'fleet_asset_register')
    if resp.status_code not in (200,):
        failures.append('fleet_asset_register: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('fleet_asset_register rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/fleet_asset_register", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('fleet_asset_register list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('fleet_asset_register list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('fleet_asset_register accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/fleet_asset_register/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('fleet_asset_register get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/fleet_asset_register/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('fleet_asset_register missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/customer_site_records", payload, AUTH, 'customer_site_records')
    if resp.status_code not in (200,):
        failures.append('customer_site_records: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('customer_site_records rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/customer_site_records", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('customer_site_records list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('customer_site_records list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('customer_site_records accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/customer_site_records/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('customer_site_records get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/customer_site_records/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('customer_site_records missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/hire_agreements_booking", payload, AUTH, 'hire_agreements_booking')
    if resp.status_code not in (200,):
        failures.append('hire_agreements_booking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('hire_agreements_booking rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/hire_agreements_booking", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('hire_agreements_booking list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('hire_agreements_booking list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('hire_agreements_booking accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/hire_agreements_booking/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('hire_agreements_booking get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/hire_agreements_booking/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('hire_agreements_booking missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/rate_card_quoting", payload, AUTH, 'rate_card_quoting')
    if resp.status_code not in (200,):
        failures.append('rate_card_quoting: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('rate_card_quoting rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/rate_card_quoting", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('rate_card_quoting list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('rate_card_quoting list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('rate_card_quoting accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/rate_card_quoting/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('rate_card_quoting get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/rate_card_quoting/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('rate_card_quoting missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/hire_invoicing_and_receivables", payload, AUTH, 'hire_invoicing_and_receivables')
    if resp.status_code not in (200,):
        failures.append('hire_invoicing_and_receivables: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('hire_invoicing_and_receivables rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/hire_invoicing_and_receivables", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('hire_invoicing_and_receivables list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('hire_invoicing_and_receivables list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('hire_invoicing_and_receivables accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/hire_invoicing_and_receivables/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('hire_invoicing_and_receivables get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/hire_invoicing_and_receivables/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('hire_invoicing_and_receivables missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/delivery_pickup_scheduling", payload, AUTH, 'delivery_pickup_scheduling')
    if resp.status_code not in (200,):
        failures.append('delivery_pickup_scheduling: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('delivery_pickup_scheduling rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/delivery_pickup_scheduling", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('delivery_pickup_scheduling list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('delivery_pickup_scheduling list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('delivery_pickup_scheduling accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/delivery_pickup_scheduling/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('delivery_pickup_scheduling get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/delivery_pickup_scheduling/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('delivery_pickup_scheduling missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/maintenance_servicing", payload, AUTH, 'maintenance_servicing')
    if resp.status_code not in (200,):
        failures.append('maintenance_servicing: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('maintenance_servicing rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/maintenance_servicing", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('maintenance_servicing list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('maintenance_servicing list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('maintenance_servicing accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/maintenance_servicing/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('maintenance_servicing get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/maintenance_servicing/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('maintenance_servicing missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/condition_damage_reporting", payload, AUTH, 'condition_damage_reporting')
    if resp.status_code not in (200,):
        failures.append('condition_damage_reporting: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('condition_damage_reporting rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/condition_damage_reporting", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('condition_damage_reporting list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('condition_damage_reporting list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('condition_damage_reporting accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/condition_damage_reporting/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('condition_damage_reporting get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/condition_damage_reporting/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('condition_damage_reporting missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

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

    payload = {}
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
    resp, _corr = _post_accepting("/v1/insurance", payload, AUTH, 'insurance')
    if resp.status_code not in (200,):
        failures.append('insurance: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('insurance rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/insurance", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('insurance list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('insurance list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('insurance accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/insurance/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('insurance get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/insurance/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('insurance missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/search", payload, AUTH, 'search')
    if resp.status_code not in (200,):
        failures.append('search: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('search rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/search", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('search list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('search list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('search accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/search/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('search get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/search/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('search missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {}
    resp, _corr = _post_accepting("/v1/voice", payload, AUTH, 'voice')
    if resp.status_code not in (200,):
        failures.append('voice: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('voice rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/voice", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('voice list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('voice list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('voice accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/voice/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('voice get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/voice/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('voice missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    assert not failures, "; ".join(failures)
