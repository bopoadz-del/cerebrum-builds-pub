"""Configuration reads through the vendored config block."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "config"
BLOCK_IDS = ["config"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    key = domain.text(data.get("key"), "contract")
    answer = execute("config", {"block": key}, action="get")
    if block_refused(answer):
        return {"ok": False, "error": "config block refused: %s" % answer.get("error")}
    result = {
        "key": key,
        "config": answer if isinstance(answer, dict) else {},
        "configured": bool(answer),
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
