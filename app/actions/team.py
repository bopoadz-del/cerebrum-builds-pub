"""Team records through the vendored team block."""

from __future__ import annotations

from app import domain
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "team"
BLOCK_IDS = ["team"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    member = domain.text(data.get("member"), "operator")
    answer = execute("team", {"user_id": member}, action="list_teams")
    if block_refused(answer):
        return {"ok": False, "error": "team block refused: %s" % answer.get("error")}
    result = {
        "team_reference": domain.text(data.get("team_reference")),
        "member": member,
        "role": domain.text(data.get("role"), "contracts_manager"),
        "teams": answer.get("teams", []) if isinstance(answer, dict) else [],
        "count": answer.get("count", 0) if isinstance(answer, dict) else 0,
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
