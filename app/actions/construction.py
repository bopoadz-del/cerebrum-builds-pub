"""Construction capability (reused construction block).

SCOPE
READS:  caller input (document text); the construction analyser.
WRITES: caller output only (the HTTP route persists the analysis record).
NEVER:  store writes from the handler, network egress.
"""

from __future__ import annotations

import json

from app.actions._support import block_failed, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "construction"
ENTITY = "construction"
BLOCK_IDS = ["construction"]
BLOCK_DEFAULT_ACTIONS = {"construction": BLOCK_DEFAULT_ACTIONS.get("construction")}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("construction_action") or "analyze")
    if action != "analyze":
        return refuse("unknown construction action: %s" % action)

    document = text(payload.get("document_text") or "contract commercial document")
    analysis_type = text(payload.get("analysis_type") or "generic")
    result = execute(
        "construction",
        {"text": document},
        action=BLOCK_DEFAULT_ACTIONS.get("construction"),
        params={"analysis_type": analysis_type},
    )
    failure = block_failed(result)
    if failure:
        return refuse("construction block refused: %s" % failure)

    answer = result.get("result") if isinstance(result, dict) else {}
    record = {
        "id": payload.get("id"),
        "document_text": document,
        "analysis_type": analysis_type,
        "findings": json.dumps(answer.get("findings", []) if isinstance(answer, dict) else [], sort_keys=True, default=str),
        "quantities": json.dumps(answer.get("quantities", {}) if isinstance(answer, dict) else {}, sort_keys=True, default=str),
        "construction_action": action,
        "authority_label": "layer 3: formulas",
    }
    return ok(record)
