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
    payload = {'certificate_number': 'sample', 'contract_reference': 'sample', 'certificate_period': 'sample', 'valuation_date': 'sample', 'completion_date': 'sample', 'boq_lines': 'sample', 'measured_amount': 1.5, 'previously_certified_amount': 1.5, 'gross_amount': 1.5, 'retention_amount': 1.5, 'retention_balance': 1.5, 'delay_damages_amount': 1.5, 'vat_amount': 1.5, 'net_amount': 1.5, 'status': 'draft', 'status_trail': 'sample', 'certificate_action': 'raise', 'actor': 'sample', 'actor_role': 'contracts_manager', 'client_reviewer': 'sample', 'client_response': 'pending', 'signoff_status': 'sample', 'note': 'sample', 'retention_authority_label': 'sample', 'delay_damages_authority_label': 'sample', 'vat_authority_label': 'sample', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/interim_payment_certificates", payload, AUTH, 'interim_payment_certificates')
    if resp.status_code not in (200,):
        failures.append('interim_payment_certificates: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('interim_payment_certificates: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('interim_payment_certificates: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('interim_payment_certificates: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/interim_payment_certificates", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('interim_payment_certificates list: HTTP ' + str(listed.status_code))

    payload = {'contract_reference': 'sample', 'retention_percentage': 1.0, 'retention_cap': 1.5, 'retention_release_trigger': 'on_issue', 'retention_half_release_fraction': 1.5, 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'delay_damages_grace_days': 1, 'vat_enabled': True, 'vat_rate': 1.5, 'settings_action': 'set', 'configured': True, 'settings_source': 'sample', 'authority_label': 'sample', 'settings_fingerprint': 'sample', 'retention_release_policy': 'sample', 'retention_release_share': 1.5, 'vat_applicable': True}
    resp, _corr = _post_accepting("/v1/commercial_settings_control", payload, AUTH, 'commercial_settings_control')
    if resp.status_code not in (200,):
        failures.append('commercial_settings_control: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('commercial_settings_control: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('commercial_settings_control: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('commercial_settings_control: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/commercial_settings_control", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('commercial_settings_control list: HTTP ' + str(listed.status_code))

    payload = {'contract_reference': 'sample', 'certificate_reference': 'sample', 'certified_amount': 1.5, 'retention_percentage': 1.0, 'retention_withheld': 1.5, 'retention_released': 1.5, 'retention_balance': 1.5, 'previous_balance': 1.5, 'retention_cap': 1.5, 'release_trigger': 'on_issue', 'cap_applied': True, 'ledger_action': 'calculate', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/retention_ledger", payload, AUTH, 'retention_ledger')
    if resp.status_code not in (200,):
        failures.append('retention_ledger: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('retention_ledger: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('retention_ledger: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('retention_ledger: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/retention_ledger", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('retention_ledger list: HTTP ' + str(listed.status_code))

    payload = {'contract_reference': 'sample', 'certificate_reference': 'sample', 'completion_date': 'sample', 'period_end_date': 'sample', 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'previously_deducted': 1.5, 'days_late': 1, 'deduction_amount': 1.5, 'cap_reached': True, 'traced_completion_date': 'sample', 'deduction_action': 'calculate', 'damages_due': 1.5, 'incremental_due': 1.5, 'cap_remaining': 1.5, 'cap_remaining_after': 1.5, 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/delay_damages_deduction", payload, AUTH, 'delay_damages_deduction')
    if resp.status_code not in (200,):
        failures.append('delay_damages_deduction: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('delay_damages_deduction: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('delay_damages_deduction: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('delay_damages_deduction: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/delay_damages_deduction", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('delay_damages_deduction list: HTTP ' + str(listed.status_code))

    payload = {'certificate_reference': 'sample', 'client_reviewer': 'sample', 'signoff_decision': 'pending', 'response_note': 'sample', 'routed_at': 'sample', 'responded_at': 'sample', 'channel': 'sample', 'signoff_action': 'route', 'response_state': 'sample', 'delivery_status': 'sample', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/client_reviewer_signoff", payload, AUTH, 'client_reviewer_signoff')
    if resp.status_code not in (200,):
        failures.append('client_reviewer_signoff: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('client_reviewer_signoff: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('client_reviewer_signoff: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('client_reviewer_signoff: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/client_reviewer_signoff", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('client_reviewer_signoff list: HTTP ' + str(listed.status_code))

    payload = {'member_name': 'sample', 'member_role': 'contracts_manager', 'resource': 'sample', 'requested_permission': 'raise', 'allowed': True, 'permission_action': 'check', 'role_known': True, 'decision': 'sample', 'permissions': 'sample', 'permission_matrix': 'sample', 'authority_label': 'sample'}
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

    payload = {'document_id': 'sample', 'document_type': 'conditions_of_contract', 'filename': 'sample', 'source_text': 'sample', 'content_hash': 'sample', 'clause_reference': 'sample', 'clause_text': 'sample', 'answer': 'sample', 'extracted_clauses': 'sample', 'grounding_action': 'ingest', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/contract_document_grounding", payload, AUTH, 'contract_document_grounding')
    if resp.status_code not in (200,):
        failures.append('contract_document_grounding: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('contract_document_grounding: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('contract_document_grounding: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('contract_document_grounding: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/contract_document_grounding", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('contract_document_grounding list: HTTP ' + str(listed.status_code))

    payload = {'certificate_reference': 'sample', 'export_format': 'json', 'include_retention': True, 'include_delay_damages': True, 'content_type': 'sample', 'export_content': 'sample', 'generated_at': 'sample', 'export_action': 'view', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/certificate_view_and_export", payload, AUTH, 'certificate_view_and_export')
    if resp.status_code not in (200,):
        failures.append('certificate_view_and_export: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        try:
            body = resp.json()
        except Exception:
            failures.append('certificate_view_and_export: response is not JSON')
        else:
            if not isinstance(body, dict):
                failures.append('certificate_view_and_export: JSON body is not a dict')
            # A connector with no credentials answers as a DECLARED
            # STUB -- ok:true, naming what is unavailable. That IS the
            # right answer before the operator configures it. Judged
            # only when THIS response declares itself a stub at the top
            # level; a stubbed block nested inside a capability's result
            # is that capability's business, and ok:false stays allowed.
            elif 'blocks_unavailable' in body:
                unavailable = body.get('blocks_unavailable')
                if body.get('ok') is not True or not unavailable:
                    failures.append('certificate_view_and_export: declared stub must be ok:true' + ' and name blocks_unavailable')
            listed = client.get("/v1/certificate_view_and_export", headers=AUTH)
            if listed.status_code not in (200,):
                failures.append('certificate_view_and_export list: HTTP ' + str(listed.status_code))

    payload = {'event': 'sample', 'entity': 'sample', 'actor': 'sample', 'detail': 'sample', 'audit_action': 'log', 'entries': 'sample', 'entry_id': 'sample', 'ledger_count': 1, 'chain_verified': True, 'payload_hash': 'sample', 'chain_hash': 'sample', 'request_hash': 'sample', 'records_walked': 1, 'authority_label': 'sample'}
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

    payload = {'certificate_reference': 'sample', 'amount': 1.5, 'usage_units': 1, 'customer_reference': 'sample', 'billing_action': 'record_usage', 'quota_remaining': 1.5, 'authority_label': 'sample'}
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

    payload = {'snippet': 'sample', 'language': 'sample', 'code_action': 'analyze', 'analysis': 'sample', 'authority_label': 'sample'}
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

    payload = {'document_text': 'sample', 'analysis_type': 'generic', 'findings': 'sample', 'quantities': 'sample', 'construction_action': 'analyze', 'authority_label': 'sample'}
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

    payload = {'certificate_reference': 'sample', 'reviewer': 'sample', 'rating': 1, 'review_text': 'sample', 'review_action': 'get_reviews', 'review_id': 'sample', 'submitted': True, 'reviews': 'sample', 'authority_label': 'sample'}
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

    payload = {'member_name': 'sample', 'member_role': 'contracts_manager', 'email': 'guest@example.com', 'team_name': 'sample', 'team_action': 'list_teams', 'team_id': 'sample', 'block_role': 'sample', 'target_member': 'sample', 'created': True, 'invited': True, 'updated': True, 'invitation_token': 'sample', 'member_count': 1, 'authority_label': 'sample'}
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

    assert not failures, "; ".join(failures)


@pytest.mark.pilot
def test_every_capability_route_accepts_payload():
    """Pilot: spec payload is accepted (ok is not False) and persisted.
    Not the factory code-phase gate."""
    failures = []
    payload = {'certificate_number': 'sample', 'contract_reference': 'sample', 'certificate_period': 'sample', 'valuation_date': 'sample', 'completion_date': 'sample', 'boq_lines': 'sample', 'measured_amount': 1.5, 'previously_certified_amount': 1.5, 'gross_amount': 1.5, 'retention_amount': 1.5, 'retention_balance': 1.5, 'delay_damages_amount': 1.5, 'vat_amount': 1.5, 'net_amount': 1.5, 'status': 'draft', 'status_trail': 'sample', 'certificate_action': 'raise', 'actor': 'sample', 'actor_role': 'contracts_manager', 'client_reviewer': 'sample', 'client_response': 'pending', 'signoff_status': 'sample', 'note': 'sample', 'retention_authority_label': 'sample', 'delay_damages_authority_label': 'sample', 'vat_authority_label': 'sample', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/interim_payment_certificates", payload, AUTH, 'interim_payment_certificates')
    if resp.status_code not in (200,):
        failures.append('interim_payment_certificates: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('interim_payment_certificates rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/interim_payment_certificates", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('interim_payment_certificates list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('interim_payment_certificates list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('interim_payment_certificates accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/interim_payment_certificates/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('interim_payment_certificates get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/interim_payment_certificates/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('interim_payment_certificates missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'contract_reference': 'sample', 'retention_percentage': 1.0, 'retention_cap': 1.5, 'retention_release_trigger': 'on_issue', 'retention_half_release_fraction': 1.5, 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'delay_damages_grace_days': 1, 'vat_enabled': True, 'vat_rate': 1.5, 'settings_action': 'set', 'configured': True, 'settings_source': 'sample', 'authority_label': 'sample', 'settings_fingerprint': 'sample', 'retention_release_policy': 'sample', 'retention_release_share': 1.5, 'vat_applicable': True}
    resp, _corr = _post_accepting("/v1/commercial_settings_control", payload, AUTH, 'commercial_settings_control')
    if resp.status_code not in (200,):
        failures.append('commercial_settings_control: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('commercial_settings_control rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/commercial_settings_control", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('commercial_settings_control list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('commercial_settings_control list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('commercial_settings_control accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/commercial_settings_control/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('commercial_settings_control get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/commercial_settings_control/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('commercial_settings_control missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'contract_reference': 'sample', 'certificate_reference': 'sample', 'certified_amount': 1.5, 'retention_percentage': 1.0, 'retention_withheld': 1.5, 'retention_released': 1.5, 'retention_balance': 1.5, 'previous_balance': 1.5, 'retention_cap': 1.5, 'release_trigger': 'on_issue', 'cap_applied': True, 'ledger_action': 'calculate', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/retention_ledger", payload, AUTH, 'retention_ledger')
    if resp.status_code not in (200,):
        failures.append('retention_ledger: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('retention_ledger rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/retention_ledger", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('retention_ledger list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('retention_ledger list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('retention_ledger accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/retention_ledger/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('retention_ledger get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/retention_ledger/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('retention_ledger missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'contract_reference': 'sample', 'certificate_reference': 'sample', 'completion_date': 'sample', 'period_end_date': 'sample', 'delay_damages_rate': 1.5, 'delay_damages_cap': 1.5, 'previously_deducted': 1.5, 'days_late': 1, 'deduction_amount': 1.5, 'cap_reached': True, 'traced_completion_date': 'sample', 'deduction_action': 'calculate', 'damages_due': 1.5, 'incremental_due': 1.5, 'cap_remaining': 1.5, 'cap_remaining_after': 1.5, 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/delay_damages_deduction", payload, AUTH, 'delay_damages_deduction')
    if resp.status_code not in (200,):
        failures.append('delay_damages_deduction: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('delay_damages_deduction rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/delay_damages_deduction", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('delay_damages_deduction list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('delay_damages_deduction list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('delay_damages_deduction accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/delay_damages_deduction/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('delay_damages_deduction get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/delay_damages_deduction/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('delay_damages_deduction missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'certificate_reference': 'sample', 'client_reviewer': 'sample', 'signoff_decision': 'pending', 'response_note': 'sample', 'routed_at': 'sample', 'responded_at': 'sample', 'channel': 'sample', 'signoff_action': 'route', 'response_state': 'sample', 'delivery_status': 'sample', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/client_reviewer_signoff", payload, AUTH, 'client_reviewer_signoff')
    if resp.status_code not in (200,):
        failures.append('client_reviewer_signoff: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('client_reviewer_signoff rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/client_reviewer_signoff", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('client_reviewer_signoff list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('client_reviewer_signoff list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('client_reviewer_signoff accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/client_reviewer_signoff/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('client_reviewer_signoff get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/client_reviewer_signoff/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('client_reviewer_signoff missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'member_name': 'sample', 'member_role': 'contracts_manager', 'resource': 'sample', 'requested_permission': 'raise', 'allowed': True, 'permission_action': 'check', 'role_known': True, 'decision': 'sample', 'permissions': 'sample', 'permission_matrix': 'sample', 'authority_label': 'sample'}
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

    payload = {'document_id': 'sample', 'document_type': 'conditions_of_contract', 'filename': 'sample', 'source_text': 'sample', 'content_hash': 'sample', 'clause_reference': 'sample', 'clause_text': 'sample', 'answer': 'sample', 'extracted_clauses': 'sample', 'grounding_action': 'ingest', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/contract_document_grounding", payload, AUTH, 'contract_document_grounding')
    if resp.status_code not in (200,):
        failures.append('contract_document_grounding: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('contract_document_grounding rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/contract_document_grounding", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('contract_document_grounding list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('contract_document_grounding list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('contract_document_grounding accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/contract_document_grounding/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('contract_document_grounding get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/contract_document_grounding/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('contract_document_grounding missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'certificate_reference': 'sample', 'export_format': 'json', 'include_retention': True, 'include_delay_damages': True, 'content_type': 'sample', 'export_content': 'sample', 'generated_at': 'sample', 'export_action': 'view', 'authority_label': 'sample'}
    resp, _corr = _post_accepting("/v1/certificate_view_and_export", payload, AUTH, 'certificate_view_and_export')
    if resp.status_code not in (200,):
        failures.append('certificate_view_and_export: HTTP ' + str(resp.status_code) + ': ' + resp.text[:200] + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    elif resp.json().get('ok') is False:
        failures.append('certificate_view_and_export rejected a payload built from its own schema: ' + str(resp.json().get('error')) + (' [tester already tried the values the route named: ' + '; '.join(_corr) + ']' if _corr else ''))
    else:
        listed = client.get("/v1/certificate_view_and_export", headers=AUTH)
        listed_body = listed.json() if listed.content else {}
        if listed.status_code not in (200,):
            failures.append('certificate_view_and_export list: HTTP ' + str(listed.status_code))
        elif isinstance(listed_body, dict) and listed_body.get('ok') is False:
            failures.append('certificate_view_and_export list refused: ' + str(listed_body.get('error') or listed_body)[:200])
        else:
            rows = _listed(listed_body)
            if not rows:
                failures.append('certificate_view_and_export accepted a record but persisted nothing')
            else:
                item_id = rows[0].get('id')
                got = client.get(f"/v1/certificate_view_and_export/{item_id}", headers=AUTH)
                if got.status_code not in (200,):
                    failures.append('certificate_view_and_export get: HTTP ' + str(got.status_code))
                missing = client.get("/v1/certificate_view_and_export/999999", headers=AUTH)
                if missing.status_code != 404:
                    failures.append('certificate_view_and_export missing id: HTTP ' + str(missing.status_code) + ' (expected 404)')

    payload = {'event': 'sample', 'entity': 'sample', 'actor': 'sample', 'detail': 'sample', 'audit_action': 'log', 'entries': 'sample', 'entry_id': 'sample', 'ledger_count': 1, 'chain_verified': True, 'payload_hash': 'sample', 'chain_hash': 'sample', 'request_hash': 'sample', 'records_walked': 1, 'authority_label': 'sample'}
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

    payload = {'certificate_reference': 'sample', 'amount': 1.5, 'usage_units': 1, 'customer_reference': 'sample', 'billing_action': 'record_usage', 'quota_remaining': 1.5, 'authority_label': 'sample'}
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

    payload = {'snippet': 'sample', 'language': 'sample', 'code_action': 'analyze', 'analysis': 'sample', 'authority_label': 'sample'}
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

    payload = {'document_text': 'sample', 'analysis_type': 'generic', 'findings': 'sample', 'quantities': 'sample', 'construction_action': 'analyze', 'authority_label': 'sample'}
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

    payload = {'certificate_reference': 'sample', 'reviewer': 'sample', 'rating': 1, 'review_text': 'sample', 'review_action': 'get_reviews', 'review_id': 'sample', 'submitted': True, 'reviews': 'sample', 'authority_label': 'sample'}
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

    payload = {'member_name': 'sample', 'member_role': 'contracts_manager', 'email': 'guest@example.com', 'team_name': 'sample', 'team_action': 'list_teams', 'team_id': 'sample', 'block_role': 'sample', 'target_member': 'sample', 'created': True, 'invited': True, 'updated': True, 'invitation_token': 'sample', 'member_count': 1, 'authority_label': 'sample'}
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

    assert not failures, "; ".join(failures)
