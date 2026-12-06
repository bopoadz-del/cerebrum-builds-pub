"""Capability manifest for the Factory kernel roster."""

from __future__ import annotations

from typing import Any, Dict, List

from app.models import MODELS

CAPABILITIES: List[Dict[str, Any]] = [
    {
        "id": capability_id,
        "entity": cls.ENTITY,
        "fields": list(cls.FIELDS),
    }
    for capability_id, cls in MODELS.items()
]
# --- BEGIN factory block: stamped by the Factory, edits here are replaced ---
import json


from pathlib import Path


from typing import Any, Dict, Optional


JOBS = [{'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'http_routes': ['GET /v1/catalog'], 'gate': 'every referenced block id is dual-registered; gaps enumerated', 'read_only': True}, {'kernel': 'CLONER', 'title': 'Block stocker', 'mandate': "Vendor each resolved block's source at a pinned commit, plus the local dispatch runtime those shims stand on, plus the kit packs the Factory shelf assigns those blocks to, so handlers import blocks instead of calling the store over HTTP. Write only vendor/**, kits/**, and blocks.lock.json. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/inventory'], 'gate': 'every vendored block imports with no network configured', 'read_only': False}, {'kernel': 'WRITER', 'title': 'Platform manufacturer', 'mandate': "Manufacture the platform over the vendored stock: capability handlers, domain models, persistence, the HTTP surface (including each kernel's job routes), UI wiring, and GENERATE logic for the gaps the collector reported. The coding agent writes those artifacts inside WRITER lanes. Do not touch tests/ or vendor/.", 'agent': 'manufacture', 'http_routes': ['GET /v1/capabilities', 'POST /v1/{capability}', 'GET /v1/{capability}', 'GET /v1/{capability}/{id}', 'PUT /v1/{capability}/{id}', 'DELETE /v1/{capability}/{id}', 'POST /v1/work_queue', 'POST /v1/work_queue/{id}/process', 'GET /v1/work_queue'], 'gate': 'workspace imports and type-checks clean', 'read_only': False}, {'kernel': 'TESTER', 'title': 'Acceptance inspector', 'mandate': "Write and run the code-phase suite against what the WRITER produced (imports, dispatch load, models, routes answer JSON, handle() returns a mapping) and bounce those failures for another writer pass. Store-backed execute-all is pilot coverage, not this gate. The harness's acceptance IS the tester — do not consult the coding agent for extra cases. Never patch app/. Never run the suite over HTTP — GET /v1/gates describes coverage only.", 'agent': 'none', 'http_routes': ['GET /v1/gates'], 'gate': "code-phase suite green (pytest -m 'not pilot')", 'read_only': False}, {'kernel': 'STORE_MANAGER', 'title': 'Store registrar', 'mandate': "Keep the store's books: register what this platform cloned and at which commit. This minimal form records the clone register and applies no store op. Harvesting improvements back upstream and admitting client-driven net-new capability remain unbuilt. Exact answers — no agent.", 'agent': 'none', 'http_routes': ['GET /v1/provenance'], 'gate': 'store_manager.assert_store_op_allowed passes for every op applied', 'read_only': False}]


CATALOG = {'kernel': 'COLLECTOR', 'title': 'Binding surveyor', 'mandate': "Emit intake_blueprint.v1 (COLLECTOR output IS that object — vertical, capabilities with customer words + normalized id, roles/users, data sources, integrations, constraints, done_when, each field carrying the chat turn it came from). Resolve each capability's declared block ids into harvestable contracts. Name every capability with no block as an explicit gap so the WRITER authors that logic — never drop it from the plan. Consult the coding agent for a report-only endorse/mismatch review of each binding. Do not invent block ids, do not mutate the plan, and write nothing.", 'agent': 'consult', 'resolved_blocks': ['audit', 'auth', 'code', 'config', 'database', 'email', 'image', 'notification', 'webhook'], 'gaps': ['product_core'], 'bindings': [{'capability_id': 'product_core', 'block_ids': [], 'gap': True}, {'capability_id': 'audit', 'block_ids': ['audit'], 'gap': False}, {'capability_id': 'auth', 'block_ids': ['auth'], 'gap': False}, {'capability_id': 'code', 'block_ids': ['code'], 'gap': False}, {'capability_id': 'config', 'block_ids': ['config'], 'gap': False}, {'capability_id': 'database', 'block_ids': ['database'], 'gap': False}, {'capability_id': 'email', 'block_ids': ['email'], 'gap': False}, {'capability_id': 'image', 'block_ids': ['image'], 'gap': False}, {'capability_id': 'notification', 'block_ids': ['notification'], 'gap': False}, {'capability_id': 'webhook', 'block_ids': ['webhook'], 'gap': False}], 'agent_reviews': [{'capability_id': 'product_core', 'block_ids': [], 'verdict': 'mismatch', 'reason': 'No blocks bound at all — explicit gap, not a wrong pairing: kernel/template generation has no harvestable contract, so the WRITER must author this logic; flag at tender review.'}, {'capability_id': 'audit', 'block_ids': ['audit'], 'verdict': 'endorse', 'reason': 'Audit block contract (log/query/export/verify_chain/tamper_check) directly serves audit logging and chain verification.'}, {'capability_id': 'auth', 'block_ids': ['auth'], 'verdict': 'endorse', 'reason': 'validate, check_permission, check_rate_limit and create/revoke/rotate_key cover the auth capability end to end.'}, {'capability_id': 'code', 'block_ids': ['code'], 'verdict': 'endorse', 'reason': 'Contract (execute Python/JS, analyze code for issues) matches code execution and analysis.'}, {'capability_id': 'config', 'block_ids': ['config'], 'verdict': 'endorse', 'reason': 'get/get_all/set are sufficient for configuration read and update.'}, {'capability_id': 'database', 'block_ids': ['database'], 'verdict': 'endorse', 'reason': 'query/insert/update/delete plus create_table/list_tables cover data access and schema ops.'}, {'capability_id': 'email', 'block_ids': ['email'], 'verdict': 'endorse', 'reason': 'send/send_template/validate_address match outbound email needs.'}, {'capability_id': 'image', 'block_ids': ['image'], 'verdict': 'endorse', 'reason': 'Local metadata + OCR analysis matches the image capability; note no cloud vision — acceptable if scope stays local.'}, {'capability_id': 'notification', 'block_ids': ['notification'], 'verdict': 'endorse', 'reason': 'send/broadcast over Email, Webhook, Slack, MCP plus health align with multi-channel notification.'}, {'capability_id': 'webhook', 'block_ids': ['webhook'], 'verdict': 'endorse', 'reason': 'Block id matches capability and is plausibly the delivery mechanism; contract lists no actions, so the WRITER should confirm dispatch/retry surface.'}], 'agent_model': 'deepseek-flash'}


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
