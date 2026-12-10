"""bim_extractor capability handler.

Bound block(s): bim_extractor. The action travels as the action= keyword; the
record stays domain data. A refusing block fails the handler closed.
"""

from __future__ import annotations

from typing import Any, Dict

from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "bim_extractor"
ENTITY = "bim_extractor"
BLOCK_IDS = ('bim_extractor',)
BLOCK_DEFAULT_ACTIONS = {'bim_extractor': None}

READS = ["caller.input"]
WRITES = ["caller.output"]
NEVER = []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    return run_blocks(CAPABILITY_ID, dict(payload or {}), BLOCK_IDS, BLOCK_DEFAULT_ACTIONS)
