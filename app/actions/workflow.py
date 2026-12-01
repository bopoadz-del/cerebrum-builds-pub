"""Workflow inspection through the vendored workflow block."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "workflow"
BLOCK_IDS = ["workflow"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    answer = execute("workflow", {}, action="list")
    if block_refused(answer):
        return {"ok": False, "error": "workflow block refused: %s" % answer.get("error")}
    result = {
        "pipeline": domain.text(data.get("pipeline")),
        "steps": domain.text(data.get("steps")),
        "pipelines": answer.get("pipelines", []) if isinstance(answer, dict) else [],
        "count": answer.get("count", 0) if isinstance(answer, dict) else 0,
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
