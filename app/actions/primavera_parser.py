"""primavera_parser capability handler.

Bound block(s): primavera_parser. The action travels as the action= keyword; the
record stays domain data. A refusing block fails the handler closed.
"""

from __future__ import annotations

from typing import Any, Dict

from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "primavera_parser"
ENTITY = "primavera_parser"
BLOCK_IDS = ('primavera_parser',)
BLOCK_DEFAULT_ACTIONS = {'primavera_parser': None}

READS = ["caller.input"]
WRITES = ["caller.output"]
NEVER = []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    return run_blocks(CAPABILITY_ID, dict(payload or {}), BLOCK_IDS, BLOCK_DEFAULT_ACTIONS)
