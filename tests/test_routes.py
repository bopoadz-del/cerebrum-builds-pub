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
    payload = {'reference': 'sample', 'status': 'open', 'contractor_name': 'sample', 'contact_email': 'guest@example.com', 'city': 'Gold Coast', 'active_suburbs': 'sample', 'service_menu': 'sample', 'base_price': 'email', 'abn': 'sample', 'service_radius_km': 1.0}
    resp, _corr = _post_accepting("/v1/contractor_profiles_service_menu_and_suburbs", payload, AUTH, 'contractor_profiles_service_menu_and_suburbs')
    if resp.status_code not in (200,):
        failures.append('contractor_profiles_service_menu_and_suburbs: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contractor_profiles_service_menu_and_suburbs: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contractor_profiles_service_menu_and_suburbs: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contractor_profiles_service_menu_and_suburbs: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contractor_profiles_service_menu_and_suburbs", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contractor_profiles_service_menu_and_suburbs list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'weekday': 'Monday', 'start_time': '10:00:00', 'end_time': '10:00:00', 'capacity': 1.0, 'available': True}
    resp, _corr = _post_accepting("/v1/contractor_availability_and_schedule", payload, AUTH, 'contractor_availability_and_schedule')
    if resp.status_code not in (200,):
        failures.append('contractor_availability_and_schedule: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contractor_availability_and_schedule: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contractor_availability_and_schedule: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contractor_availability_and_schedule: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contractor_availability_and_schedule", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contractor_availability_and_schedule list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'suburb': 'sample', 'service': 'sample', 'booking_date': '2026-09-03', 'start_time': '10:00:00', 'budget_min': 1.5, 'budget_max': 1.5, 'confirmation_mode': 'pending_owner_decision'}
    resp, _corr = _post_accepting("/v1/customer_browse_and_book_by_suburb_and_availabil", payload, AUTH, 'customer_browse_and_book_by_suburb_and_availabil')
    if resp.status_code not in (200,):
        failures.append('customer_browse_and_book_by_suburb_and_availabil: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('customer_browse_and_book_by_suburb_and_availabil: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('customer_browse_and_book_by_suburb_and_availabil: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('customer_browse_and_book_by_suburb_and_availabil: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/customer_browse_and_book_by_suburb_and_availabil", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('customer_browse_and_book_by_suburb_and_availabil list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'job_id': 'sample', 'amount': 1.5, 'platform_fee': 1.5, 'contractor_payout': 1.5, 'customer_signoff': True, 'payout_released': True}
    resp, _corr = _post_accepting("/v1/aud_escrow_and_payout_split", payload, AUTH, 'aud_escrow_and_payout_split')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS']):
        failures.append('aud_escrow_and_payout_split: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/aud_escrow_and_payout_split", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('aud_escrow_and_payout_split list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'insurance_certificate', 'document_text': 'sample', 'document_hash': 'sample', 'approver': 'sample', 'decision': 'pending', 'certification_status': 'pending'}
    resp, _corr = _post_accepting("/v1/contractor_onboarding_and_document_certification", payload, AUTH, 'contractor_onboarding_and_document_certification')
    if resp.status_code not in (200,):
        failures.append('contractor_onboarding_and_document_certification: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contractor_onboarding_and_document_certification: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contractor_onboarding_and_document_certification: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contractor_onboarding_and_document_certification: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contractor_onboarding_and_document_certification", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contractor_onboarding_and_document_certification list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'job_id': 'sample', 'release_refused': True, 'reason_code': 'not_stated', 'blocking_status': 'blocked', 'reason': 'sample'}
    resp, _corr = _post_accepting("/v1/customer_non_release_blocking", payload, AUTH, 'customer_non_release_blocking')
    if resp.status_code not in (200,):
        failures.append('customer_non_release_blocking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('customer_non_release_blocking: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('customer_non_release_blocking: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('customer_non_release_blocking: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/customer_non_release_blocking", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('customer_non_release_blocking list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'job_id': 'sample', 'case_summary': 'sample', 'photo_count': 1.0, 'attachment_count': 1.0, 'officer_decision': 'pending', 'officer_id': 'sample', 'decision_rationale': 'sample'}
    resp, _corr = _post_accepting("/v1/dispute_cases_with_evidence_and_officer_decision", payload, AUTH, 'dispute_cases_with_evidence_and_officer_decision')
    if resp.status_code not in (200,):
        failures.append('dispute_cases_with_evidence_and_officer_decision: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('dispute_cases_with_evidence_and_officer_decision: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('dispute_cases_with_evidence_and_officer_decision: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('dispute_cases_with_evidence_and_officer_decision: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/dispute_cases_with_evidence_and_officer_decision", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('dispute_cases_with_evidence_and_officer_decision list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'event_type': 'booking_created', 'channel': 'calendar', 'recipient': 'sample', 'message': 'sample'}
    resp, _corr = _post_accepting("/v1/calendar_sync_and_sms_notifications", payload, AUTH, 'calendar_sync_and_sms_notifications')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['GOOGLE_CALENDAR_SYNC_CREDENTIALS', 'SMS_GATEWAY_TWILIO_CREDENTIALS']):
        failures.append('calendar_sync_and_sms_notifications: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming GOOGLE_CALENDAR_SYNC_CREDENTIALS, SMS_GATEWAY_TWILIO_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/calendar_sync_and_sms_notifications", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('calendar_sync_and_sms_notifications list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'event_name': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample', 'principal_id': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'language': 'python', 'operation': 'analyze', 'source_code': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'analysis_type': 'generic'}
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

    payload = {'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'query': 'sample', 'access_token': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'generic'}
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

    payload = {'reference': 'sample', 'status': 'open', 'file_name': 'sample', 'content': 'sample', 'operation': 'list'}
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

    payload = {'reference': 'sample', 'status': 'open', 'filename': 'sample', 'content': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'url': 'sample', 'operation': 'extract_links', 'provider': 'mock'}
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

    payload = {'reference': 'sample', 'status': 'open', 'endpoint_name': 'sample', 'target_url': 'sample', 'event_type': 'sample'}
    resp, _corr = _post_accepting("/v1/webhook", payload, AUTH, 'webhook')
    if resp.status_code not in (200,):
        failures.append('webhook: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('webhook: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('webhook: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('webhook: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/webhook", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('webhook list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'operation': 'validate_address', 'recipient': 'guest@example.com', 'subject': 'sample', 'body': 'sample'}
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

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {'reference': 'sample', 'status': 'open', 'contractor_name': 'sample', 'contact_email': 'guest@example.com', 'city': 'Gold Coast', 'active_suburbs': 'sample', 'service_menu': 'sample', 'base_price': 'email', 'abn': 'sample', 'service_radius_km': 1.0}
    resp, _corr = _post_accepting("/v1/contractor_profiles_service_menu_and_suburbs", payload, AUTH, 'contractor_profiles_service_menu_and_suburbs')
    if resp.status_code not in (200,):
        failures.append('contractor_profiles_service_menu_and_suburbs: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contractor_profiles_service_menu_and_suburbs rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contractor_profiles_service_menu_and_suburbs", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contractor_profiles_service_menu_and_suburbs list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contractor_profiles_service_menu_and_suburbs list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contractor_profiles_service_menu_and_suburbs accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contractor_profiles_service_menu_and_suburbs/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contractor_profiles_service_menu_and_suburbs get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contractor_profiles_service_menu_and_suburbs/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contractor_profiles_service_menu_and_suburbs missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'weekday': 'Monday', 'start_time': '10:00:00', 'end_time': '10:00:00', 'capacity': 1.0, 'available': True}
    resp, _corr = _post_accepting("/v1/contractor_availability_and_schedule", payload, AUTH, 'contractor_availability_and_schedule')
    if resp.status_code not in (200,):
        failures.append('contractor_availability_and_schedule: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contractor_availability_and_schedule rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contractor_availability_and_schedule", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contractor_availability_and_schedule list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contractor_availability_and_schedule list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contractor_availability_and_schedule accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contractor_availability_and_schedule/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contractor_availability_and_schedule get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contractor_availability_and_schedule/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contractor_availability_and_schedule missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'suburb': 'sample', 'service': 'sample', 'booking_date': '2026-09-03', 'start_time': '10:00:00', 'budget_min': 1.5, 'budget_max': 1.5, 'confirmation_mode': 'pending_owner_decision'}
    resp, _corr = _post_accepting("/v1/customer_browse_and_book_by_suburb_and_availabil", payload, AUTH, 'customer_browse_and_book_by_suburb_and_availabil')
    if resp.status_code not in (200,):
        failures.append('customer_browse_and_book_by_suburb_and_availabil: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('customer_browse_and_book_by_suburb_and_availabil rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/customer_browse_and_book_by_suburb_and_availabil", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('customer_browse_and_book_by_suburb_and_availabil list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('customer_browse_and_book_by_suburb_and_availabil list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('customer_browse_and_book_by_suburb_and_availabil accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/customer_browse_and_book_by_suburb_and_availabil/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('customer_browse_and_book_by_suburb_and_availabil get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/customer_browse_and_book_by_suburb_and_availabil/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('customer_browse_and_book_by_suburb_and_availabil missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'job_id': 'sample', 'amount': 1.5, 'platform_fee': 1.5, 'contractor_payout': 1.5, 'customer_signoff': True, 'payout_released': True}
    resp, _corr = _post_accepting("/v1/aud_escrow_and_payout_split", payload, AUTH, 'aud_escrow_and_payout_split')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS']):
        failures.append('aud_escrow_and_payout_split: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming STRIPE_CARD_PAYMENTS_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/aud_escrow_and_payout_split", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('aud_escrow_and_payout_split list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'insurance_certificate', 'document_text': 'sample', 'document_hash': 'sample', 'approver': 'sample', 'decision': 'pending', 'certification_status': 'pending'}
    resp, _corr = _post_accepting("/v1/contractor_onboarding_and_document_certification", payload, AUTH, 'contractor_onboarding_and_document_certification')
    if resp.status_code not in (200,):
        failures.append('contractor_onboarding_and_document_certification: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contractor_onboarding_and_document_certification rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contractor_onboarding_and_document_certification", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contractor_onboarding_and_document_certification list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contractor_onboarding_and_document_certification list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contractor_onboarding_and_document_certification accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contractor_onboarding_and_document_certification/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contractor_onboarding_and_document_certification get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contractor_onboarding_and_document_certification/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contractor_onboarding_and_document_certification missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'job_id': 'sample', 'release_refused': True, 'reason_code': 'not_stated', 'blocking_status': 'blocked', 'reason': 'sample'}
    resp, _corr = _post_accepting("/v1/customer_non_release_blocking", payload, AUTH, 'customer_non_release_blocking')
    if resp.status_code not in (200,):
        failures.append('customer_non_release_blocking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('customer_non_release_blocking rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/customer_non_release_blocking", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('customer_non_release_blocking list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('customer_non_release_blocking list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('customer_non_release_blocking accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/customer_non_release_blocking/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('customer_non_release_blocking get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/customer_non_release_blocking/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('customer_non_release_blocking missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'job_id': 'sample', 'case_summary': 'sample', 'photo_count': 1.0, 'attachment_count': 1.0, 'officer_decision': 'pending', 'officer_id': 'sample', 'decision_rationale': 'sample'}
    resp, _corr = _post_accepting("/v1/dispute_cases_with_evidence_and_officer_decision", payload, AUTH, 'dispute_cases_with_evidence_and_officer_decision')
    if resp.status_code not in (200,):
        failures.append('dispute_cases_with_evidence_and_officer_decision: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('dispute_cases_with_evidence_and_officer_decision rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/dispute_cases_with_evidence_and_officer_decision", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('dispute_cases_with_evidence_and_officer_decision list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('dispute_cases_with_evidence_and_officer_decision list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('dispute_cases_with_evidence_and_officer_decision accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/dispute_cases_with_evidence_and_officer_decision/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('dispute_cases_with_evidence_and_officer_decision get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/dispute_cases_with_evidence_and_officer_decision/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('dispute_cases_with_evidence_and_officer_decision missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'event_type': 'booking_created', 'channel': 'calendar', 'recipient': 'sample', 'message': 'sample'}
    resp, _corr = _post_accepting("/v1/calendar_sync_and_sms_notifications", payload, AUTH, 'calendar_sync_and_sms_notifications')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['GOOGLE_CALENDAR_SYNC_CREDENTIALS', 'SMS_GATEWAY_TWILIO_CREDENTIALS']):
        failures.append('calendar_sync_and_sms_notifications: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming GOOGLE_CALENDAR_SYNC_CREDENTIALS, SMS_GATEWAY_TWILIO_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/calendar_sync_and_sms_notifications", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('calendar_sync_and_sms_notifications list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'event_name': 'sample', 'resource_type': 'sample', 'resource_id': 'sample', 'details': 'sample', 'principal_id': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'language': 'python', 'operation': 'analyze', 'source_code': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'analysis_type': 'generic'}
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

    payload = {'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'query': 'sample', 'access_token': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'generic'}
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

    payload = {'reference': 'sample', 'status': 'open', 'file_name': 'sample', 'content': 'sample', 'operation': 'list'}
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

    payload = {'reference': 'sample', 'status': 'open', 'filename': 'sample', 'content': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'url': 'sample', 'operation': 'extract_links', 'provider': 'mock'}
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

    payload = {'reference': 'sample', 'status': 'open', 'endpoint_name': 'sample', 'target_url': 'sample', 'event_type': 'sample'}
    resp, _corr = _post_accepting("/v1/webhook", payload, AUTH, 'webhook')
    if resp.status_code not in (200,):
        failures.append('webhook: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('webhook rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/webhook", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('webhook list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('webhook list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('webhook accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/webhook/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('webhook get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/webhook/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('webhook missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'operation': 'validate_address', 'recipient': 'guest@example.com', 'subject': 'sample', 'body': 'sample'}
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

    assert not failures, "; ".join(failures)
