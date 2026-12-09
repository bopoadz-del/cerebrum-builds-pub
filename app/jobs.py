# --- BEGIN factory block: stamped by the Factory, edits here are replaced ---
import json


from pathlib import Path


from typing import Any, Dict, Optional


JOBS = [{'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'http_routes': ['GET /v1/catalog'], 'gate': 'every referenced block id is dual-registered; gaps enumerated', 'read_only': True}, {'kernel': 'CLONER', 'title': 'Block stocker', 'mandate': "Vendor each resolved block's source at a pinned commit, plus the local dispatch runtime those shims stand on, plus the kit packs the Factory shelf assigns those blocks to, so handlers import blocks instead of calling the store over HTTP. Write only vendor/**, kits/**, and blocks.lock.json. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/inventory'], 'gate': 'every vendored block imports with no network configured', 'read_only': False}, {'kernel': 'WRITER', 'title': 'Platform manufacturer', 'mandate': "Manufacture the platform over the vendored stock: capability handlers, domain models, persistence, the HTTP surface (including each kernel's job routes), UI wiring, and GENERATE logic for the gaps the collector reported. The coding agent writes those artifacts inside WRITER lanes. Do not touch tests/ or vendor/.", 'agent': 'manufacture', 'http_routes': ['GET /v1/capabilities', 'POST /v1/{capability}', 'GET /v1/{capability}', 'GET /v1/{capability}/{id}', 'PUT /v1/{capability}/{id}', 'DELETE /v1/{capability}/{id}', 'POST /v1/work_queue', 'POST /v1/work_queue/{id}/process', 'GET /v1/work_queue'], 'gate': 'workspace imports and type-checks clean', 'read_only': False}, {'kernel': 'TESTER', 'title': 'Acceptance inspector', 'mandate': "Write and run the code-phase suite against what the WRITER produced (imports, dispatch load, models, routes answer JSON, handle() returns a mapping) and bounce those failures for another writer pass. Store-backed execute-all is pilot coverage, not this gate. The harness's acceptance IS the tester — do not consult the coding agent for extra cases. Never patch app/. Never run the suite over HTTP — GET /v1/gates describes coverage only.", 'agent': 'none', 'http_routes': ['GET /v1/gates'], 'gate': "code-phase suite green (pytest -m 'not pilot')", 'read_only': False}, {'kernel': 'STORE_MANAGER', 'title': 'Store registrar', 'mandate': "Keep the store's books: register what this platform cloned and at which commit. This minimal form records the clone register and applies no store op. Harvesting improvements back upstream and admitting client-driven net-new capability remain unbuilt. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/provenance'], 'gate': 'store_manager.assert_store_op_allowed passes for every op applied', 'read_only': False}]


CATALOG = {'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'resolved_blocks': ['database', 'transaction_state_machine', 'vendor_catalog', 'dispatch_matching', 'auth', 'offer_bidding', 'audit', 'capture', 'code', 'config', 'email', 'team', 'voice', 'notification'], 'gaps': ['quotes_and_invoices', 'document_upload_and_price_list'], 'bindings': [{'capability_id': 'customer_records', 'block_ids': ['database'], 'gap': False}, {'capability_id': 'booking_management', 'block_ids': ['transaction_state_machine'], 'gap': False}, {'capability_id': 'contractor_roster', 'block_ids': ['vendor_catalog'], 'gap': False}, {'capability_id': 'office_dispatch_view', 'block_ids': ['dispatch_matching'], 'gap': False}, {'capability_id': 'quotes_and_invoices', 'block_ids': [], 'gap': True}, {'capability_id': 'contractor_field_view', 'block_ids': ['auth'], 'gap': False}, {'capability_id': 'claim_pool_mode_optional', 'block_ids': ['offer_bidding'], 'gap': False}, {'capability_id': 'document_upload_and_price_list', 'block_ids': [], 'gap': True}, {'capability_id': 'audit', 'block_ids': ['audit'], 'gap': False}, {'capability_id': 'capture', 'block_ids': ['capture'], 'gap': False}, {'capability_id': 'code', 'block_ids': ['code'], 'gap': False}, {'capability_id': 'config', 'block_ids': ['config'], 'gap': False}, {'capability_id': 'email', 'block_ids': ['email'], 'gap': False}, {'capability_id': 'team', 'block_ids': ['team'], 'gap': False}, {'capability_id': 'voice', 'block_ids': ['voice'], 'gap': False}, {'capability_id': 'notification', 'block_ids': ['notification'], 'gap': False}], 'agent_reviews': [{'capability_id': 'customer_records', 'block_ids': ['database'], 'verdict': 'endorse', 'reason': 'Database CRUD/table actions directly support customer record storage and retrieval.'}, {'capability_id': 'booking_management', 'block_ids': ['transaction_state_machine'], 'verdict': 'endorse', 'reason': 'State machine handles booking lifecycle, actor guards, idempotent replay, and audit.'}, {'capability_id': 'contractor_roster', 'block_ids': ['vendor_catalog'], 'verdict': 'endorse', 'reason': 'Vendor registration, service areas, availability, and status snapshots fit a contractor roster.'}, {'capability_id': 'office_dispatch_view', 'block_ids': ['dispatch_matching'], 'verdict': 'endorse', 'reason': 'Dispatch matching provides assignment, accept/reject, timeout, and release data for the office view.'}, {'capability_id': 'quotes_and_invoices', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block ids bound — explicit gap; WRITER must author quote/invoice logic.'}, {'capability_id': 'contractor_field_view', 'block_ids': ['auth'], 'verdict': 'mismatch', 'reason': 'Auth only covers access control; no field job, schedule, or contractor workflow data.'}, {'capability_id': 'claim_pool_mode_optional', 'block_ids': ['offer_bidding'], 'verdict': 'mismatch', 'reason': 'Bidding/offers and ranking do not implement first-come claim-pool locking/assignment semantics.'}, {'capability_id': 'document_upload_and_price_list', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No block ids bound — explicit gap; WRITER must author upload and price-list logic.'}, {'capability_id': 'audit', 'block_ids': ['audit'], 'verdict': 'endorse', 'reason': 'Audit log/query/export/verify/tamper-check actions directly support auditing.'}, {'capability_id': 'capture', 'block_ids': ['capture'], 'verdict': 'endorse', 'reason': 'Capture block provides image ingestion, OCR, AI structuring, and vector storage.'}, {'capability_id': 'code', 'block_ids': ['code'], 'verdict': 'endorse', 'reason': 'Code block executes Python/JS and analyzes code, matching the capability.'}, {'capability_id': 'config', 'block_ids': ['config'], 'verdict': 'endorse', 'reason': 'Config get/get_all/set actions support configuration management.'}, {'capability_id': 'email', 'block_ids': ['email'], 'verdict': 'endorse', 'reason': 'Email send/template/validate actions support email capability.'}, {'capability_id': 'team', 'block_ids': ['team'], 'verdict': 'endorse', 'reason': 'Team block provides team/member/role management actions.'}, {'capability_id': 'voice', 'block_ids': ['voice'], 'verdict': 'endorse', 'reason': 'Voice block provides TTS and STT.'}, {'capability_id': 'notification', 'block_ids': ['notification'], 'verdict': 'endorse', 'reason': 'Notification block sends via email/webhook/Slack/MCP and supports broadcast/health.'}], 'agent_model': 'deepseek-flash'}


CAPABILITIES = []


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
