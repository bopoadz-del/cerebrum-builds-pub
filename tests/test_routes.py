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
    payload = {'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_address': 'sample', 'notes': 'sample'}
    resp, _corr = _post_accepting("/v1/customer_records", payload, AUTH, 'customer_records')
    if resp.status_code not in (200,):
        failures.append('customer_records: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('customer_records: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('customer_records: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('customer_records: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/customer_records", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('customer_records list: HTTP ' + str(listed.status_code))

    payload = {'customer_id': 'sample', 'contractor_id': 'sample', 'service': 'sample', 'property_type': 'sample', 'rooms': 1, 'requested_at': '2026-09-03T10:00:00', 'price': 1.5, 'status': 'enquiry', 'notes': 'sample'}
    resp, _corr = _post_accepting("/v1/booking_management", payload, AUTH, 'booking_management')
    if resp.status_code not in (200,):
        failures.append('booking_management: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('booking_management: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('booking_management: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('booking_management: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/booking_management", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('booking_management list: HTTP ' + str(listed.status_code))

    payload = {'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_area': 'sample', 'capacity': 1, 'active': True, 'specialties': 'sample'}
    resp, _corr = _post_accepting("/v1/contractor_roster", payload, AUTH, 'contractor_roster')
    if resp.status_code not in (200,):
        failures.append('contractor_roster: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contractor_roster: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contractor_roster: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contractor_roster: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contractor_roster", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contractor_roster list: HTTP ' + str(listed.status_code))

    payload = {'booking_id': 'sample', 'contractor_id': 'sample', 'requested_at': 'sample', 'suburb': 'sample', 'status': 'incoming', 'job_id': 'sample', 'required_skill': 'sample'}
    resp, _corr = _post_accepting("/v1/office_dispatch_view", payload, AUTH, 'office_dispatch_view')
    if resp.status_code not in (200,):
        failures.append('office_dispatch_view: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('office_dispatch_view: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('office_dispatch_view: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('office_dispatch_view: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/office_dispatch_view", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('office_dispatch_view list: HTTP ' + str(listed.status_code))

    payload = {'booking_id': 'sample', 'customer_id': 'sample', 'service': 'sample', 'rooms': 1, 'price': 1.5, 'tax_treatment': 'exclusive', 'tax_amount': 1.5, 'total': 1.5, 'deposit': 1.5, 'document_type': 'quote', 'currency': 'sample'}
    resp, _corr = _post_accepting("/v1/quotes_and_invoices", payload, AUTH, 'quotes_and_invoices')
    if resp.status_code not in (200,):
        failures.append('quotes_and_invoices: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('quotes_and_invoices: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('quotes_and_invoices: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('quotes_and_invoices: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/quotes_and_invoices", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('quotes_and_invoices list: HTTP ' + str(listed.status_code))

    payload = {'contractor_id': 'sample', 'booking_id': 'sample', 'service_address': 'sample', 'contact_phone': 'sample', 'requested_at': 'sample', 'status': 'enquiry'}
    resp, _corr = _post_accepting("/v1/contractor_field_view", payload, AUTH, 'contractor_field_view')
    if resp.status_code not in (200,):
        failures.append('contractor_field_view: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contractor_field_view: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contractor_field_view: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contractor_field_view: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contractor_field_view", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contractor_field_view list: HTTP ' + str(listed.status_code))

    payload = {'booking_id': 'sample', 'contractor_id': 'sample', 'offer_amount': 1.5, 'mode': 'office_assign', 'status': 'sample'}
    resp, _corr = _post_accepting("/v1/claim_pool_mode_optional", payload, AUTH, 'claim_pool_mode_optional')
    if resp.status_code not in (200,):
        failures.append('claim_pool_mode_optional: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('claim_pool_mode_optional: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('claim_pool_mode_optional: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('claim_pool_mode_optional: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/claim_pool_mode_optional", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('claim_pool_mode_optional list: HTTP ' + str(listed.status_code))

    payload = {'filename': 'sample', 'content_type': 'sample', 'content': 'sample', 'question': 'sample', 'document_id': 'sample', 'chunk_count': 1.0}
    resp, _corr = _post_accepting("/v1/document_upload_and_price_list", payload, AUTH, 'document_upload_and_price_list')
    if resp.status_code not in (200,):
        failures.append('document_upload_and_price_list: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('document_upload_and_price_list: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('document_upload_and_price_list: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('document_upload_and_price_list: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/document_upload_and_price_list", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('document_upload_and_price_list list: HTTP ' + str(listed.status_code))

    payload = {'actor': 'sample', 'event': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'}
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

    payload = {'raw_text': 'sample', 'source': 'sample', 'tags': 'sample'}
    resp, _corr = _post_accepting("/v1/capture", payload, AUTH, 'capture')
    if resp.status_code not in (200,):
        failures.append('capture: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('capture: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('capture: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('capture: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/capture", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('capture list: HTTP ' + str(listed.status_code))

    payload = {'code': 'sample', 'language': 'sample', 'operation': 'sample', 'purpose': 'sample'}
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

    payload = {'key': 'sample', 'value': 'email', 'namespace': 'platform'}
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

    payload = {'to_address': 'guest@example.com', 'subject': 'sample', 'body': 'sample', 'template': 'sample'}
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

    payload = {'user_id': 'sample', 'name': 'sample', 'slug': 'sample', 'plan': 'sample', 'role': 'sample'}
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

    payload = {'text': 'sample', 'language': 'sample', 'operation': 'sample', 'provider': 'sample'}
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

    payload = {'recipient': 'sample', 'topic': 'sample', 'message': 'sample', 'channel': 'sample'}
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
    payload = {'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_address': 'sample', 'notes': 'sample'}
    resp, _corr = _post_accepting("/v1/customer_records", payload, AUTH, 'customer_records')
    if resp.status_code not in (200,):
        failures.append('customer_records: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('customer_records rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/customer_records", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('customer_records list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('customer_records list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('customer_records accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/customer_records/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('customer_records get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/customer_records/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('customer_records missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'customer_id': 'sample', 'contractor_id': 'sample', 'service': 'sample', 'property_type': 'sample', 'rooms': 1, 'requested_at': '2026-09-03T10:00:00', 'price': 1.5, 'status': 'enquiry', 'notes': 'sample'}
    resp, _corr = _post_accepting("/v1/booking_management", payload, AUTH, 'booking_management')
    if resp.status_code not in (200,):
        failures.append('booking_management: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('booking_management rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/booking_management", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('booking_management list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('booking_management list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('booking_management accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/booking_management/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('booking_management get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/booking_management/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('booking_management missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'full_name': 'sample', 'phone': 'sample', 'email': 'guest@example.com', 'service_area': 'sample', 'capacity': 1, 'active': True, 'specialties': 'sample'}
    resp, _corr = _post_accepting("/v1/contractor_roster", payload, AUTH, 'contractor_roster')
    if resp.status_code not in (200,):
        failures.append('contractor_roster: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contractor_roster rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contractor_roster", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contractor_roster list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contractor_roster list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contractor_roster accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contractor_roster/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contractor_roster get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contractor_roster/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contractor_roster missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'booking_id': 'sample', 'contractor_id': 'sample', 'requested_at': 'sample', 'suburb': 'sample', 'status': 'incoming', 'job_id': 'sample', 'required_skill': 'sample'}
    resp, _corr = _post_accepting("/v1/office_dispatch_view", payload, AUTH, 'office_dispatch_view')
    if resp.status_code not in (200,):
        failures.append('office_dispatch_view: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('office_dispatch_view rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/office_dispatch_view", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('office_dispatch_view list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('office_dispatch_view list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('office_dispatch_view accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/office_dispatch_view/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('office_dispatch_view get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/office_dispatch_view/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('office_dispatch_view missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'booking_id': 'sample', 'customer_id': 'sample', 'service': 'sample', 'rooms': 1, 'price': 1.5, 'tax_treatment': 'exclusive', 'tax_amount': 1.5, 'total': 1.5, 'deposit': 1.5, 'document_type': 'quote', 'currency': 'sample'}
    resp, _corr = _post_accepting("/v1/quotes_and_invoices", payload, AUTH, 'quotes_and_invoices')
    if resp.status_code not in (200,):
        failures.append('quotes_and_invoices: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('quotes_and_invoices rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/quotes_and_invoices", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('quotes_and_invoices list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('quotes_and_invoices list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('quotes_and_invoices accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/quotes_and_invoices/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('quotes_and_invoices get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/quotes_and_invoices/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('quotes_and_invoices missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'contractor_id': 'sample', 'booking_id': 'sample', 'service_address': 'sample', 'contact_phone': 'sample', 'requested_at': 'sample', 'status': 'enquiry'}
    resp, _corr = _post_accepting("/v1/contractor_field_view", payload, AUTH, 'contractor_field_view')
    if resp.status_code not in (200,):
        failures.append('contractor_field_view: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contractor_field_view rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contractor_field_view", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contractor_field_view list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contractor_field_view list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contractor_field_view accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contractor_field_view/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contractor_field_view get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contractor_field_view/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contractor_field_view missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'booking_id': 'sample', 'contractor_id': 'sample', 'offer_amount': 1.5, 'mode': 'office_assign', 'status': 'sample'}
    resp, _corr = _post_accepting("/v1/claim_pool_mode_optional", payload, AUTH, 'claim_pool_mode_optional')
    if resp.status_code not in (200,):
        failures.append('claim_pool_mode_optional: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('claim_pool_mode_optional rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/claim_pool_mode_optional", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('claim_pool_mode_optional list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('claim_pool_mode_optional list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('claim_pool_mode_optional accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/claim_pool_mode_optional/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('claim_pool_mode_optional get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/claim_pool_mode_optional/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('claim_pool_mode_optional missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'filename': 'sample', 'content_type': 'sample', 'content': 'sample', 'question': 'sample', 'document_id': 'sample', 'chunk_count': 1.0}
    resp, _corr = _post_accepting("/v1/document_upload_and_price_list", payload, AUTH, 'document_upload_and_price_list')
    if resp.status_code not in (200,):
        failures.append('document_upload_and_price_list: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('document_upload_and_price_list rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/document_upload_and_price_list", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('document_upload_and_price_list list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('document_upload_and_price_list list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('document_upload_and_price_list accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/document_upload_and_price_list/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('document_upload_and_price_list get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/document_upload_and_price_list/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('document_upload_and_price_list missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'actor': 'sample', 'event': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample'}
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

    payload = {'raw_text': 'sample', 'source': 'sample', 'tags': 'sample'}
    resp, _corr = _post_accepting("/v1/capture", payload, AUTH, 'capture')
    if resp.status_code not in (200,):
        failures.append('capture: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('capture rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/capture", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('capture list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('capture list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('capture accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/capture/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('capture get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/capture/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('capture missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'code': 'sample', 'language': 'sample', 'operation': 'sample', 'purpose': 'sample'}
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

    payload = {'key': 'sample', 'value': 'email', 'namespace': 'platform'}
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

    payload = {'to_address': 'guest@example.com', 'subject': 'sample', 'body': 'sample', 'template': 'sample'}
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

    payload = {'user_id': 'sample', 'name': 'sample', 'slug': 'sample', 'plan': 'sample', 'role': 'sample'}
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

    payload = {'text': 'sample', 'language': 'sample', 'operation': 'sample', 'provider': 'sample'}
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

    payload = {'recipient': 'sample', 'topic': 'sample', 'message': 'sample', 'channel': 'sample'}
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
