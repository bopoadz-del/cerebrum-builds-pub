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
    payload = {'reference': 'sample', 'status': 'open', 'business_name': 'sample', 'trade': 'sample', 'service_name': 'sample', 'service_description': 'sample', 'duration_minutes': 1.5, 'price_aud': 1.5, 'requirements': 'sample', 'active_suburbs': 'sample'}
    resp, _corr = _post_accepting("/v1/subcontractor_profiles_and_service_menu", payload, AUTH, 'subcontractor_profiles_and_service_menu')
    if resp.status_code not in (200,):
        failures.append('subcontractor_profiles_and_service_menu: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('subcontractor_profiles_and_service_menu: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('subcontractor_profiles_and_service_menu: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('subcontractor_profiles_and_service_menu: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/subcontractor_profiles_and_service_menu", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('subcontractor_profiles_and_service_menu list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'suburbs': 'Southport', 'working_days': 'Mon,Tue,Wed,Thu,Fri', 'working_hours': '08:00-17:00', 'time_off': '2026-09-03', 'upcoming_jobs': 'sample'}
    resp, _corr = _post_accepting("/v1/suburb_coverage_and_availability", payload, AUTH, 'suburb_coverage_and_availability')
    if resp.status_code not in (200,):
        failures.append('suburb_coverage_and_availability: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('suburb_coverage_and_availability: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('suburb_coverage_and_availability: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('suburb_coverage_and_availability: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/suburb_coverage_and_availability", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('suburb_coverage_and_availability list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'service_name': 'sample', 'suburb': 'sample', 'booking_date': '2026-09-03', 'slot': '10:00:00', 'state': 'sample', 'amount_aud': 1.5}
    resp, _corr = _post_accepting("/v1/booking_search_and_lifecycle", payload, AUTH, 'booking_search_and_lifecycle')
    if resp.status_code not in (200,):
        failures.append('booking_search_and_lifecycle: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('booking_search_and_lifecycle: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('booking_search_and_lifecycle: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('booking_search_and_lifecycle: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/booking_search_and_lifecycle", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('booking_search_and_lifecycle list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'amount_aud': 1.5, 'platform_commission_aud': 1.5, 'contractor_payout_aud': 1.5, 'gst_treatment': 'inclusive', 'tax_aud': 1.5, 'ledger_action': 'hold'}
    resp, _corr = _post_accepting("/v1/escrow_payments_and_commission_split", payload, AUTH, 'escrow_payments_and_commission_split')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS']):
        failures.append('escrow_payments_and_commission_split: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/escrow_payments_and_commission_split", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('escrow_payments_and_commission_split list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'certificate', 'document_version': 'sample', 'expires_on': '2026-09-03', 'ai_recommendation': 'approve', 'ai_reason': 'sample', 'decision': 'pending', 'decision_reason': 'sample', 'decided_by': 'sample', 'decided_at': 'sample'}
    resp, _corr = _post_accepting("/v1/compliance_certification_and_audit", payload, AUTH, 'compliance_certification_and_audit')
    if resp.status_code not in (200,):
        failures.append('compliance_certification_and_audit: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('compliance_certification_and_audit: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('compliance_certification_and_audit: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('compliance_certification_and_audit: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/compliance_certification_and_audit", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('compliance_certification_and_audit list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'contractor_id': 'sample', 'customer_id': 'sample', 'description': 'sample', 'attachments': 'sample', 'ai_summary': 'sample', 'ai_recommendation': 'sample', 'officer_decision': 'pending', 'customer_blocked': True, 'block_reason': 'sample'}
    resp, _corr = _post_accepting("/v1/disputes_cases_and_customer_blocking", payload, AUTH, 'disputes_cases_and_customer_blocking')
    if resp.status_code not in (200,):
        failures.append('disputes_cases_and_customer_blocking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('disputes_cases_and_customer_blocking: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('disputes_cases_and_customer_blocking: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('disputes_cases_and_customer_blocking: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/disputes_cases_and_customer_blocking", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('disputes_cases_and_customer_blocking list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'event_type': 'sample', 'channel': 'email', 'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'calendar_sync': True, 'drive_document_id': 'sample'}
    resp, _corr = _post_accepting("/v1/notifications_and_integrations", payload, AUTH, 'notifications_and_integrations')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['GOOGLE_CALENDAR_SYNC_PLACEHOLDER_NOT_LIVE_CREDENTIALS', 'GOOGLE_DRIVE_DOCUMENT_STORAGE_PLACEHOLDER_NOT_LIVE_CREDENTIALS', 'SMS_GATEWAY_E_G_TWILIO_PLACEHOLDER_NOT_LIVE_CREDENTIALS']):
        failures.append('notifications_and_integrations: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming GOOGLE_CALENDAR_SYNC_PLACEHOLDER_NOT_LIVE_CREDENTIALS, GOOGLE_DRIVE_DOCUMENT_STORAGE_PLACEHOLDER_NOT_LIVE_CREDENTIALS, SMS_GATEWAY_E_G_TWILIO_PLACEHOLDER_NOT_LIVE_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/notifications_and_integrations", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('notifications_and_integrations list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'role': 'owner', 'actor': 'sample', 'bookings_total': 1, 'escrow_balance_aud': 1.5, 'pending_certifications': 1, 'open_cases': 1, 'blocked_customers': 1, 'expiring_documents': 1}
    resp, _corr = _post_accepting("/v1/admin_dashboard_and_roles", payload, AUTH, 'admin_dashboard_and_roles')
    if resp.status_code not in (200,):
        failures.append('admin_dashboard_and_roles: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('admin_dashboard_and_roles: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('admin_dashboard_and_roles: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('admin_dashboard_and_roles: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/admin_dashboard_and_roles", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('admin_dashboard_and_roles list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'actor': 'sample', 'action': 'sample', 'entity': 'sample', 'entity_id': 'sample', 'details': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'action_type': 'sample', 'principal_id': 'sample', 'payload': 'sample', 'previous_hash': 'sample', 'record_hash': 'sample'}
    resp, _corr = _post_accepting("/v1/audit_chain", payload, AUTH, 'audit_chain')
    if resp.status_code not in (200,):
        failures.append('audit_chain: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('audit_chain: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('audit_chain: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('audit_chain: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/audit_chain", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('audit_chain list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'language': 'python', 'source': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'block': 'sample', 'key': 'sample', 'value': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'layout': 'sample', 'widgets': 'sample', 'metrics': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'file_name': 'sample', 'mime_type': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'sample', 'analysis': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'payment_id': 'sample', 'booking_id': 'sample', 'amount_aud': 'email', 'currency': 'sample', 'operation': 'hold'}
    resp, _corr = _post_accepting("/v1/payment_escrow", payload, AUTH, 'payment_escrow')
    if resp.status_code not in (200,):
        failures.append('payment_escrow: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('payment_escrow: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('payment_escrow: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('payment_escrow: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/payment_escrow", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('payment_escrow list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'entity_id': 'sample', 'rating': 1, 'comment': 'sample', 'decision': 'approve'}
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

    payload = {'reference': 'sample', 'status': 'open', 'query': 'sample', 'results': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'version': 'sample', 'component': 'sample', 'changelog': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'path': 'email', 'file_name': 'sample', 'content': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'url': 'email', 'event': 'sample', 'payload': 'sample', 'delivery_status': 'sample'}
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

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {'reference': 'sample', 'status': 'open', 'business_name': 'sample', 'trade': 'sample', 'service_name': 'sample', 'service_description': 'sample', 'duration_minutes': 1.5, 'price_aud': 1.5, 'requirements': 'sample', 'active_suburbs': 'sample'}
    resp, _corr = _post_accepting("/v1/subcontractor_profiles_and_service_menu", payload, AUTH, 'subcontractor_profiles_and_service_menu')
    if resp.status_code not in (200,):
        failures.append('subcontractor_profiles_and_service_menu: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('subcontractor_profiles_and_service_menu rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/subcontractor_profiles_and_service_menu", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('subcontractor_profiles_and_service_menu list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('subcontractor_profiles_and_service_menu list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('subcontractor_profiles_and_service_menu accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/subcontractor_profiles_and_service_menu/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('subcontractor_profiles_and_service_menu get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/subcontractor_profiles_and_service_menu/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('subcontractor_profiles_and_service_menu missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'suburbs': 'Southport', 'working_days': 'Mon,Tue,Wed,Thu,Fri', 'working_hours': '08:00-17:00', 'time_off': '2026-09-03', 'upcoming_jobs': 'sample'}
    resp, _corr = _post_accepting("/v1/suburb_coverage_and_availability", payload, AUTH, 'suburb_coverage_and_availability')
    if resp.status_code not in (200,):
        failures.append('suburb_coverage_and_availability: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('suburb_coverage_and_availability rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/suburb_coverage_and_availability", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('suburb_coverage_and_availability list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('suburb_coverage_and_availability list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('suburb_coverage_and_availability accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/suburb_coverage_and_availability/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('suburb_coverage_and_availability get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/suburb_coverage_and_availability/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('suburb_coverage_and_availability missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'customer_id': 'sample', 'contractor_id': 'sample', 'service_name': 'sample', 'suburb': 'sample', 'booking_date': '2026-09-03', 'slot': '10:00:00', 'state': 'sample', 'amount_aud': 1.5}
    resp, _corr = _post_accepting("/v1/booking_search_and_lifecycle", payload, AUTH, 'booking_search_and_lifecycle')
    if resp.status_code not in (200,):
        failures.append('booking_search_and_lifecycle: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('booking_search_and_lifecycle rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/booking_search_and_lifecycle", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('booking_search_and_lifecycle list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('booking_search_and_lifecycle list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('booking_search_and_lifecycle accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/booking_search_and_lifecycle/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('booking_search_and_lifecycle get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/booking_search_and_lifecycle/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('booking_search_and_lifecycle missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'amount_aud': 1.5, 'platform_commission_aud': 1.5, 'contractor_payout_aud': 1.5, 'gst_treatment': 'inclusive', 'tax_aud': 1.5, 'ledger_action': 'hold'}
    resp, _corr = _post_accepting("/v1/escrow_payments_and_commission_split", payload, AUTH, 'escrow_payments_and_commission_split')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS']):
        failures.append('escrow_payments_and_commission_split: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming CARD_ESCROW_ACQUIRING_AND_CONTRACTOR_PAYOUTS_E_G_STRIPE_PLACEHOLDER_UNTIL_A_MERCHANT_ACCOUNT_IS_SUPPLIED_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/escrow_payments_and_commission_split", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('escrow_payments_and_commission_split list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'contractor_id': 'sample', 'document_type': 'certificate', 'document_version': 'sample', 'expires_on': '2026-09-03', 'ai_recommendation': 'approve', 'ai_reason': 'sample', 'decision': 'pending', 'decision_reason': 'sample', 'decided_by': 'sample', 'decided_at': 'sample'}
    resp, _corr = _post_accepting("/v1/compliance_certification_and_audit", payload, AUTH, 'compliance_certification_and_audit')
    if resp.status_code not in (200,):
        failures.append('compliance_certification_and_audit: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('compliance_certification_and_audit rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/compliance_certification_and_audit", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('compliance_certification_and_audit list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('compliance_certification_and_audit list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('compliance_certification_and_audit accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/compliance_certification_and_audit/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('compliance_certification_and_audit get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/compliance_certification_and_audit/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('compliance_certification_and_audit missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'booking_id': 'sample', 'contractor_id': 'sample', 'customer_id': 'sample', 'description': 'sample', 'attachments': 'sample', 'ai_summary': 'sample', 'ai_recommendation': 'sample', 'officer_decision': 'pending', 'customer_blocked': True, 'block_reason': 'sample'}
    resp, _corr = _post_accepting("/v1/disputes_cases_and_customer_blocking", payload, AUTH, 'disputes_cases_and_customer_blocking')
    if resp.status_code not in (200,):
        failures.append('disputes_cases_and_customer_blocking: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('disputes_cases_and_customer_blocking rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/disputes_cases_and_customer_blocking", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('disputes_cases_and_customer_blocking list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('disputes_cases_and_customer_blocking list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('disputes_cases_and_customer_blocking accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/disputes_cases_and_customer_blocking/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('disputes_cases_and_customer_blocking get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/disputes_cases_and_customer_blocking/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('disputes_cases_and_customer_blocking missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'event_type': 'sample', 'channel': 'email', 'recipient': 'guest@example.com', 'subject': 'sample', 'message': 'sample', 'calendar_sync': True, 'drive_document_id': 'sample'}
    resp, _corr = _post_accepting("/v1/notifications_and_integrations", payload, AUTH, 'notifications_and_integrations')
    try:
        body = resp.json()
    except Exception:
        body = None
    if not (resp.status_code == 503
            and isinstance(body, dict) and body.get('ok') is False
            and body.get('error_kind') == 'unavailable'
            and list(body.get('settings') or []) == ['GOOGLE_CALENDAR_SYNC_PLACEHOLDER_NOT_LIVE_CREDENTIALS', 'GOOGLE_DRIVE_DOCUMENT_STORAGE_PLACEHOLDER_NOT_LIVE_CREDENTIALS', 'SMS_GATEWAY_E_G_TWILIO_PLACEHOLDER_NOT_LIVE_CREDENTIALS']):
        failures.append('notifications_and_integrations: declares placeholder connector(s); want HTTP 503 error_kind unavailable naming GOOGLE_CALENDAR_SYNC_PLACEHOLDER_NOT_LIVE_CREDENTIALS, GOOGLE_DRIVE_DOCUMENT_STORAGE_PLACEHOLDER_NOT_LIVE_CREDENTIALS, SMS_GATEWAY_E_G_TWILIO_PLACEHOLDER_NOT_LIVE_CREDENTIALS, got HTTP ' + str(resp.status_code) + ': ' + resp.text[:200])
    listed = client.get("/v1/notifications_and_integrations", headers=AUTH)
    if listed.status_code not in (200,):
        failures.append('notifications_and_integrations list: HTTP ' + str(listed.status_code))

    payload = {'reference': 'sample', 'status': 'open', 'role': 'owner', 'actor': 'sample', 'bookings_total': 1, 'escrow_balance_aud': 1.5, 'pending_certifications': 1, 'open_cases': 1, 'blocked_customers': 1, 'expiring_documents': 1}
    resp, _corr = _post_accepting("/v1/admin_dashboard_and_roles", payload, AUTH, 'admin_dashboard_and_roles')
    if resp.status_code not in (200,):
        failures.append('admin_dashboard_and_roles: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('admin_dashboard_and_roles rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/admin_dashboard_and_roles", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('admin_dashboard_and_roles list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('admin_dashboard_and_roles list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('admin_dashboard_and_roles accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/admin_dashboard_and_roles/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('admin_dashboard_and_roles get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/admin_dashboard_and_roles/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('admin_dashboard_and_roles missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'actor': 'sample', 'action': 'sample', 'entity': 'sample', 'entity_id': 'sample', 'details': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'action_type': 'sample', 'principal_id': 'sample', 'payload': 'sample', 'previous_hash': 'sample', 'record_hash': 'sample'}
    resp, _corr = _post_accepting("/v1/audit_chain", payload, AUTH, 'audit_chain')
    if resp.status_code not in (200,):
        failures.append('audit_chain: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('audit_chain rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/audit_chain", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('audit_chain list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('audit_chain list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('audit_chain accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/audit_chain/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('audit_chain get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/audit_chain/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('audit_chain missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'language': 'python', 'source': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'block': 'sample', 'key': 'sample', 'value': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'layout': 'sample', 'widgets': 'sample', 'metrics': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'to': 'guest@example.com', 'subject': 'sample', 'body': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'folder_id': 'sample', 'file_name': 'sample', 'mime_type': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'document_text': 'sample', 'document_type': 'sample', 'analysis': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'payment_id': 'sample', 'booking_id': 'sample', 'amount_aud': 'email', 'currency': 'sample', 'operation': 'hold'}
    resp, _corr = _post_accepting("/v1/payment_escrow", payload, AUTH, 'payment_escrow')
    if resp.status_code not in (200,):
        failures.append('payment_escrow: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('payment_escrow rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/payment_escrow", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('payment_escrow list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('payment_escrow list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('payment_escrow accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/payment_escrow/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('payment_escrow get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/payment_escrow/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('payment_escrow missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'reference': 'sample', 'status': 'open', 'entity_id': 'sample', 'rating': 1, 'comment': 'sample', 'decision': 'approve'}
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

    payload = {'reference': 'sample', 'status': 'open', 'query': 'sample', 'results': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'version': 'sample', 'component': 'sample', 'changelog': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'path': 'email', 'file_name': 'sample', 'content': 'sample'}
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

    payload = {'reference': 'sample', 'status': 'open', 'url': 'email', 'event': 'sample', 'payload': 'sample', 'delivery_status': 'sample'}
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

    assert not failures, "; ".join(failures)
