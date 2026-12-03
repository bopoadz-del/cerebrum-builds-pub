"""Code capability (reused code block).

SCOPE
READS:  caller input (a snippet); the code block's analyser.
WRITES: caller output only (the HTTP route persists the analysis record).
NEVER:  store writes from the handler, network sandbox calls.
"""

from __future__ import annotations

import json

from app.actions._support import block_failed, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "code"
ENTITY = "code"
BLOCK_IDS = ["code"]
BLOCK_DEFAULT_ACTIONS = {"code": BLOCK_DEFAULT_ACTIONS.get("code")}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("code_action") or "analyze")
    if action != "analyze":
        return refuse("unknown code action: %s" % action)

    snippet = text(payload.get("snippet") or "# commercial calculation")
    block_input = {"code": snippet, "language": text(payload.get("language") or "python")}
    result = execute(
        "code",
        block_input,
        action=BLOCK_DEFAULT_ACTIONS.get("code"),
        params={"operation": "analyze", "language": text(payload.get("language") or "python")},
    )
    failure = block_failed(result)
    if failure:
        return refuse("code block refused: %s" % failure)

    answer = result.get("result") if isinstance(result, dict) else {}
    record = {
        "id": payload.get("id"),
        "snippet": snippet,
        "language": text(payload.get("language") or "python"),
        "code_action": action,
        "analysis": json.dumps(answer, sort_keys=True, default=str),
        "authority_label": "layer 3: formulas",
    }
    return ok(record)
