"""defects_site_qa_log capability handler.

Bound block(s): database. The action travels as the action= keyword; the
record stays domain data. A refusing block fails the handler closed.
"""

from __future__ import annotations

from typing import Any, Dict

from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "defects_site_qa_log"
ENTITY = "defects_site_qa_log"
BLOCK_IDS = ('database',)
BLOCK_DEFAULT_ACTIONS = {'database': 'query'}

READS = ["caller.input"]
WRITES = ["caller.output"]
NEVER = []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    return run_blocks(CAPABILITY_ID, dict(payload or {}), BLOCK_IDS, BLOCK_DEFAULT_ACTIONS)
