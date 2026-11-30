"""Kernel JD roster and the capability manifest.

Every capability the product ships is listed here with the entity its
route persists to, so probes and operators read one declaration.
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.models import CAPABILITY_IDS

PRODUCT_NAME = "Delivery Service Platform"

JOBS: List[Dict[str, Any]] = [
    {
        "kernel": "COLLECTOR",
        "title": "Binding surveyor",
        "mandate": "Bind the approved blueprint's capabilities to the block store inventory.",
        "http_routes": ["/v1/catalog", "/v1/capabilities"],
        "agent": "inventory",
    },
    {
        "kernel": "CLONER",
        "title": "Block stocker",
        "mandate": "Vendor the locked blocks and pin their provenance in blocks.lock.json.",
        "http_routes": ["/v1/inventory"],
        "agent": "stock",
    },
    {
        "kernel": "WRITER",
        "title": "Platform manufacturer",
        "mandate": "Author the routes, handlers, schema and UI that make the platform run.",
        "http_routes": ["/v1/capabilities", "/v1/jobs"],
        "agent": "codewhale",
    },
    {
        "kernel": "TESTER",
        "title": "Acceptance inspector",
        "mandate": "Run the code-phase and product suites and report typed failures.",
        "http_routes": ["/v1/gates"],
        "agent": "pytest",
    },
    {
        "kernel": "STORE_MANAGER",
        "title": "Store registrar",
        "mandate": "Score the acceptance floor and register the delivered product.",
        "http_routes": ["/v1/provenance"],
        "agent": "store",
    },
]

CAPABILITIES: List[Dict[str, Any]] = [
    {"id": capability, "entity": capability} for capability in CAPABILITY_IDS
]


def jobs_payload() -> Dict[str, Any]:
    return {"ok": True, "kernel": "WRITER", "jobs": JOBS}
# --- BEGIN factory block: stamped by the Factory, edits here are replaced ---
import json


from pathlib import Path


from typing import Any, Dict, Optional


JOBS = [{'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'http_routes': ['GET /v1/catalog'], 'gate': 'every referenced block id is dual-registered; gaps enumerated', 'read_only': True}, {'kernel': 'CLONER', 'title': 'Block stocker', 'mandate': "Vendor each resolved block's source at a pinned commit, plus the local dispatch runtime those shims stand on, plus the kit packs the Factory shelf assigns those blocks to, so handlers import blocks instead of calling the store over HTTP. Write only vendor/**, kits/**, and blocks.lock.json. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/inventory'], 'gate': 'every vendored block imports with no network configured', 'read_only': False}, {'kernel': 'WRITER', 'title': 'Platform manufacturer', 'mandate': "Manufacture the platform over the vendored stock: capability handlers, domain models, persistence, the HTTP surface (including each kernel's job routes), UI wiring, and GENERATE logic for the gaps the collector reported. The coding agent writes those artifacts inside WRITER lanes. Do not touch tests/ or vendor/.", 'agent': 'manufacture', 'http_routes': ['GET /v1/capabilities', 'POST /v1/{capability}', 'GET /v1/{capability}', 'GET /v1/{capability}/{id}', 'PUT /v1/{capability}/{id}', 'DELETE /v1/{capability}/{id}', 'POST /v1/work_queue', 'POST /v1/work_queue/{id}/process', 'GET /v1/work_queue'], 'gate': 'workspace imports and type-checks clean', 'read_only': False}, {'kernel': 'TESTER', 'title': 'Acceptance inspector', 'mandate': "Write and run the code-phase suite against what the WRITER produced (imports, dispatch load, models, routes answer JSON, handle() returns a mapping) and bounce those failures for another writer pass. Store-backed execute-all is pilot coverage, not this gate. The harness's acceptance IS the tester — do not consult the coding agent for extra cases. Never patch app/. Never run the suite over HTTP — GET /v1/gates describes coverage only.", 'agent': 'none', 'http_routes': ['GET /v1/gates'], 'gate': "code-phase suite green (pytest -m 'not pilot')", 'read_only': False}, {'kernel': 'STORE_MANAGER', 'title': 'Store registrar', 'mandate': "Keep the store's books: register what this platform cloned and at which commit. This minimal form records the clone register and applies no store op. Harvesting improvements back upstream and admitting client-driven net-new capability remain unbuilt. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/provenance'], 'gate': 'store_manager.assert_store_op_allowed passes for every op applied', 'read_only': False}]


CATALOG = {'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'resolved_blocks': ['vendor_catalog', 'task_listing', 'dispatch_matching', 'transaction_state_machine', 'notification', 'audit', 'code', 'construction', 'google_drive', 'insurance', 'local_drive', 'storage', 'web', 'webhook', 'email'], 'gaps': ['contractor_availability_and_schedule', 'aud_escrow_and_payout_split', 'contractor_onboarding_and_document_certification', 'customer_non_release_blocking', 'dispute_cases_with_evidence_and_officer_decision'], 'bindings': [{'capability_id': 'contractor_profiles_service_menu_and_suburbs', 'block_ids': ['vendor_catalog'], 'gap': False}, {'capability_id': 'contractor_availability_and_schedule', 'block_ids': [], 'gap': True}, {'capability_id': 'customer_browse_and_book_by_suburb_and_availabil', 'block_ids': ['task_listing', 'dispatch_matching', 'transaction_state_machine'], 'gap': False}, {'capability_id': 'aud_escrow_and_payout_split', 'block_ids': [], 'gap': True}, {'capability_id': 'contractor_onboarding_and_document_certification', 'block_ids': [], 'gap': True}, {'capability_id': 'customer_non_release_blocking', 'block_ids': [], 'gap': True}, {'capability_id': 'dispute_cases_with_evidence_and_officer_decision', 'block_ids': [], 'gap': True}, {'capability_id': 'calendar_sync_and_sms_notifications', 'block_ids': ['notification'], 'gap': False}, {'capability_id': 'audit', 'block_ids': ['audit'], 'gap': False}, {'capability_id': 'code', 'block_ids': ['code'], 'gap': False}, {'capability_id': 'construction', 'block_ids': ['construction'], 'gap': False}, {'capability_id': 'google_drive', 'block_ids': ['google_drive'], 'gap': False}, {'capability_id': 'insurance', 'block_ids': ['insurance'], 'gap': False}, {'capability_id': 'local_drive', 'block_ids': ['local_drive'], 'gap': False}, {'capability_id': 'storage', 'block_ids': ['storage'], 'gap': False}, {'capability_id': 'web', 'block_ids': ['web'], 'gap': False}, {'capability_id': 'webhook', 'block_ids': ['webhook'], 'gap': False}, {'capability_id': 'email', 'block_ids': ['email'], 'gap': False}], 'agent_reviews': [{'capability_id': 'contractor_profiles_service_menu_and_suburbs', 'block_ids': ['vendor_catalog'], 'verdict': 'endorse', 'reason': 'Vendor registration with service areas, item/pricing management and availability toggles map directly onto contractor profiles, menus and suburb coverage.'}, {'capability_id': 'contractor_availability_and_schedule', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block bound; explicit gap — WRITER must author availability windows and scheduling logic.'}, {'capability_id': 'aud_escrow_and_payout_split', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block bound; explicit gap — escrow ledger and payout split logic unauthored.'}, {'capability_id': 'contractor_onboarding_and_document_certification', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block bound; explicit gap — onboarding and document certification steps need authoring.'}, {'capability_id': 'customer_non_release_blocking', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block bound; explicit gap — non-release/blocking rule logic must be authored.'}, {'capability_id': 'dispute_cases_with_evidence_and_officer_decision', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block bound; explicit gap — case, evidence and decision workflow unauthored.'}, {'capability_id': 'calendar_sync_and_sms_notifications', 'block_ids': ['notification'], 'verdict': 'mismatch', 'reason': 'Notification contract covers Email/Webhook/Slack/MCP only; no SMS channel and no calendar sync surfaced — engineer would flag at tender review.'}, {'capability_id': 'audit', 'block_ids': ['audit'], 'verdict': 'endorse', 'reason': 'Append/query/export plus tamper-check and chain verification match the audit requirement.'}, {'capability_id': 'code', 'block_ids': ['code'], 'verdict': 'endorse', 'reason': 'Utility capability; block contract executes/analyses code as named.'}, {'capability_id': 'construction', 'block_ids': ['construction'], 'verdict': 'mismatch', 'reason': 'Construction domain container adapter in a delivery_services vertical — wrong vertical domain.'}, {'capability_id': 'google_drive', 'block_ids': ['google_drive'], 'verdict': 'endorse', 'reason': 'File operations match the named capability, subject to OAuth/access-token credentials.'}, {'capability_id': 'insurance', 'block_ids': ['insurance'], 'verdict': 'mismatch', 'reason': 'Insurance domain container adapter in a delivery_services vertical — wrong vertical domain.'}, {'capability_id': 'local_drive', 'block_ids': ['local_drive'], 'verdict': 'endorse', 'reason': 'Sandboxed list/read/write filesystem access serves the capability.'}, {'capability_id': 'storage', 'block_ids': ['storage'], 'verdict': 'endorse', 'reason': 'store/retrieve/delete/exists/list covers object persistence needs.'}, {'capability_id': 'web', 'block_ids': ['web'], 'verdict': 'endorse', 'reason': 'URL fetch/extract matches the capability.'}, {'capability_id': 'webhook', 'block_ids': ['webhook'], 'verdict': 'endorse', 'reason': 'Outbound webhook integration serves the capability; contract is thin on declared actions but sufficient.'}, {'capability_id': 'email', 'block_ids': ['email'], 'verdict': 'endorse', 'reason': 'send/send_template/validate_address match transactional email needs.'}], 'agent_model': 'deepseek-flash'}


GATES = {'kernel': 'TESTER', 'title': 'Acceptance inspector', 'mandate': "Write and run the code-phase suite against what the WRITER produced (imports, dispatch load, models, routes answer JSON, handle() returns a mapping) and bounce those failures for another writer pass. Store-backed execute-all is pilot coverage, not this gate. The harness's acceptance IS the tester — do not consult the coding agent for extra cases. Never patch app/. Never run the suite over HTTP — GET /v1/gates describes coverage only.", 'agent': 'none', 'runs_over_http': False, 'suite': [{'file': 'tests/test_smoke.py', 'covers': 'import, offline dispatch load, handle() returns a mapping', 'gated': True}, {'file': 'tests/test_smoke.py', 'covers': 'Store-backed handle() ok and nested error scan', 'marker': 'pilot', 'gated': False}, {'file': 'tests/test_models.py', 'covers': 'sqlite round-trip via store.save / store.get', 'gated': True}, {'file': 'tests/test_data_lifecycle.py', 'covers': 'Alembic up/down on populated v1, restore drill, parallel writes', 'gated': True}, {'file': 'tests/test_deploy.py', 'covers': 'Fail-closed /health, correlation logs, revision rollback identity', 'gated': True}, {'file': 'tests/test_domain_acceptance.py', 'covers': 'Ten business outcomes through execute_action', 'marker': 'pilot', 'gated': False}, {'file': 'tests/test_routes.py', 'covers': 'HTTP 200 JSON for /health, kernel jobs, and each capability POST', 'gated': True}, {'file': 'tests/test_routes.py', 'covers': 'Store-backed POST accepted (ok is not False) and persisted', 'marker': 'pilot', 'gated': False}, {'file': 'tests/agent_domain_cases.py', 'covers': 'optional coding-agent domain mutations of spec payloads', 'optional': True, 'gated': False}]}


def _read_workspace_json(relative: str) -> Optional[Dict[str, Any]]:
    path = Path(__file__).resolve().parents[1] / relative
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _job(kernel: str) -> Dict[str, Any]:
    for item in JOBS:
        if item['kernel'] == kernel:
            return dict(item)
    return {'kernel': kernel}


def inventory() -> Dict[str, Any]:
    payload = _job('CLONER')
    payload['lock'] = _read_workspace_json('blocks.lock.json') or {
        'schema': 'blocks.lock.v1',
        'blocks': {},
    }
    return payload


def provenance() -> Dict[str, Any]:
    payload = _job('STORE_MANAGER')
    payload['build'] = _read_workspace_json('docs/build_provenance.json') or {}
    lock = _read_workspace_json('blocks.lock.json') or {}
    payload['clones'] = lock.get('blocks') or {}
    payload['store_ops'] = []
    return payload
# --- END factory block ---
