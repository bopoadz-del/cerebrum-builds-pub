"""historical_benchmark capability handler.

Bound block(s): historical_benchmark. The action travels as the action= keyword; the
record stays domain data. A refusing block fails the handler closed.
"""

from __future__ import annotations

from typing import Any, Dict

from app.action_support import run_blocks

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "historical_benchmark"
ENTITY = "historical_benchmark"
BLOCK_IDS = ('historical_benchmark',)
BLOCK_DEFAULT_ACTIONS = {'historical_benchmark': None}

READS = ["caller.input"]
WRITES = ["caller.output"]
NEVER = []


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    return run_blocks(CAPABILITY_ID, dict(payload or {}), BLOCK_IDS, BLOCK_DEFAULT_ACTIONS)
