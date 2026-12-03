"""Role-based permissions for the five-person commercial team (auth block).

SCOPE
READS:  caller input; the auth block's permission contract; the role matrix
        declared below.
WRITES: caller output only (the HTTP route persists the check record).
NEVER:  store writes from the handler, tokens in code.

The matrix is the platform's policy -- it is data in this module, not a
branch per caller. A role's permissions are answered for every request, so
the decision and the whole grant set travel with the record.
"""

from __future__ import annotations

from typing import Dict, Tuple

from app.actions._support import block_failed, boolean, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute
from app.formulas import role_can

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "role_based_permissions"
ENTITY = "role_based_permissions"
BLOCK_IDS = ["auth"]
BLOCK_DEFAULT_ACTIONS = {"auth": BLOCK_DEFAULT_ACTIONS.get("auth")}

# contracts manager, quantity surveyor, site engineer, finance, client reviewer
ROLE_MATRIX: Dict[str, Tuple[str, ...]] = {
    "contracts_manager": (
        "raise", "review", "approve", "issue", "configure", "view", "export",
    ),
    "quantity_surveyor": ("raise", "view", "export"),
    "site_engineer": ("raise", "view"),
    "finance": ("review", "approve", "issue", "view", "export"),
    "client_reviewer": ("respond", "view", "export"),
}


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("permission_action") or "check")
    if action != "check":
        return refuse("unknown permission action: %s" % action)

    role = text(payload.get("member_role") or "quantity_surveyor")
    permission = text(payload.get("requested_permission") or "view")
    resource = text(payload.get("resource") or "payment_certificates")

    block_input = {
        "api_key": text(payload.get("member_name") or "platform-member"),
        "block": resource,
    }
    result = execute(
        "auth",
        block_input,
        action="check_permission",
    )
    failure = block_failed(result)
    if failure:
        return refuse("auth block refused: %s" % failure)

    grants = tuple(ROLE_MATRIX.get(role, ()))
    allowed = role_can(role, permission) and permission in grants
    record = {
        "id": payload.get("id"),
        "member_name": text(payload.get("member_name")),
        "member_role": role,
        "resource": resource,
        "requested_permission": permission,
        "allowed": boolean(allowed),
        "permission_action": action,
        "role_known": boolean(role in ROLE_MATRIX),
        "decision": "granted" if allowed else "denied",
        "permissions": list(grants),
        "permission_matrix": {
            name: list(values) for name, values in ROLE_MATRIX.items()
        },
        "authority_label": "layer 1: certified",
    }
    return ok(record)
