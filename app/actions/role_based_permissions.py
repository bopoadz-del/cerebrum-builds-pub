"""Five-role permission enforcement, backed by the vendored auth block."""

from __future__ import annotations

from app import domain, security
from app.authority import PROCEDURES, label
from app.dispatch import block_refused, execute


AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "role_based_permissions"
BLOCK_IDS = ["auth"]


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    role = domain.text(data.get("role"), security.CONTRACTS_MANAGER)
    if not security.role_known(role):
        return domain.refusal(
            "role", "not_allowed", "role must be one of the five contract roles",
            security.ROLES,
        )
    permission = domain.text(data.get("permission"), "read")
    principal = domain.text(data.get("principal"), "operator")

    auth_answer = execute("auth", {"api_key": domain.text(data.get("api_key"))}, action="validate")
    if block_refused(auth_answer):
        return {"ok": False, "error": "auth block refused: %s" % auth_answer.get("error")}

    allowed = security.is_allowed(role, permission)
    result = {
        "principal": principal,
        "role": role,
        "permission": permission,
        "allowed": allowed,
        "visible_scope": security.visible_scope(role),
        "granted_permissions": sorted(security.permissions_for(role)),
        "external_role": role == security.CLIENT_REVIEWER,
        "auth_valid": bool(auth_answer.get("valid")),
        "auth_reason": auth_answer.get("reason"),
    }
    return {"ok": True, "result": result, **label(PROCEDURES)}
