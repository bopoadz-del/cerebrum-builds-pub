"""Code analysis through the vendored code block (no execution)."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "code"
BLOCK_IDS = ["code"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    source = domain.text(data.get("code"), "value = 1")
    answer = execute("code", {"code": source}, operation="analyze")
    if block_refused(answer):
        return {"ok": False, "error": "code block refused: %s" % answer.get("error")}
    result = {
        "operation": "analyze",
        "analysis": {k: v for k, v in answer.items() if k not in {"status"}},
        "source_length": len(source),
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
