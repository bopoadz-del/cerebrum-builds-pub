"""Team capability (reused team block).

SCOPE
READS:  caller input; the team block's membership contract; team state.
WRITES: caller output only (the HTTP route persists the team record).
NEVER:  store writes from the handler, invented members.

The commercial team's five roles are the platform's roles; the block's own
owner/admin/developer/member/viewer vocabulary stays the storage contract, so
each product role is mapped explicitly and both are reported.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from app.actions._support import block_failed, ok, refuse, text
from app.block_inputs import BLOCK_DEFAULT_ACTIONS
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "team"
ENTITY = "team"
BLOCK_IDS = ["team"]
BLOCK_DEFAULT_ACTIONS = {"team": BLOCK_DEFAULT_ACTIONS.get("team")}

ACTIONS = (
    "create_team",
    "list_teams",
    "get_team",
    "get_members",
    "invite_member",
    "set_role",
    "remove_member",
    "accept_invitation",
    "check_permission",
)

# contracts manager, quantity surveyor, site engineer, finance, client reviewer
PRODUCT_TO_BLOCK = {
    "contracts_manager": "admin",
    "quantity_surveyor": "member",
    "site_engineer": "member",
    "finance": "member",
    "client_reviewer": "viewer",
}
BLOCK_TO_PRODUCT = {
    "owner": "contracts_manager",
    "admin": "contracts_manager",
    "developer": "quantity_surveyor",
    "member": "quantity_surveyor",
    "viewer": "client_reviewer",
}


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug or "commercial-team"


def _block_role(product_role: str) -> str:
    return PRODUCT_TO_BLOCK.get(text(product_role), "member")


def _call(block_input: Dict[str, Any], action: str) -> Dict[str, Any]:
    return execute(
        "team",
        block_input,
        action=action,
        params={"action": action},
    )


def _answer(result: Dict[str, Any]) -> Dict[str, Any]:
    value = result.get("result") if isinstance(result, dict) else {}
    return value if isinstance(value, dict) else {}


def _team_owner(team_id: str, fallback: str) -> str:
    """The owner of the team, read from the block's persisted state."""
    result = _call({"team_id": team_id, "user_id": fallback}, "get_team")
    answer = _answer(result) if not block_failed(result) else {}
    team = answer.get("team") if isinstance(answer.get("team"), dict) else answer
    return text(team.get("owner_id") or fallback)


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("team_action") or "list_teams")
    if action not in ACTIONS:
        return refuse("unknown team action: %s" % action)

    member_name = text(payload.get("member_name") or "platform-member")
    product_role = text(payload.get("member_role") or "quantity_surveyor")
    block_role = _block_role(product_role)
    team_name = text(payload.get("team_name") or member_name or "Commercial Team")
    team_id = text(payload.get("team_id"))
    email = text(payload.get("email") or (member_name if "@" in member_name else ""))

    block_input: Dict[str, Any] = {
        "user_id": member_name,
        "name": team_name,
        "slug": _slug(team_name),
        "email": email,
        "role": block_role,
        "team_id": team_id,
    }

    if action in ("invite_member", "set_role", "remove_member", "get_members", "get_team"):
        if not team_id:
            listed = _call({"user_id": member_name}, "list_teams")
            if block_failed(listed):
                return refuse("team block refused: %s" % block_failed(listed))
            teams = _answer(listed).get("teams") or []
            if teams:
                team_id = text(teams[0].get("id") or teams[0].get("team_id"))
        block_input["team_id"] = team_id

    if action in ("invite_member", "set_role", "remove_member"):
        actor = text(payload.get("actor") or _team_owner(team_id, member_name))
        block_input["user_id"] = actor
        block_input["invited_by"] = actor
        block_input["actor_id"] = actor
        if action == "invite_member" and not email:
            return refuse("invite_member needs the invitee's email")
        if action == "set_role":
            target = text(payload.get("target_member") or member_name)
            block_input["target_user_id"] = target
            block_input["role"] = block_role

    if action == "check_permission":
        block_input["permission"] = text(payload.get("requested_permission") or "view")

    if action == "accept_invitation":
        block_input["token"] = text(payload.get("invitation_token"))
        block_input["user_id"] = text(payload.get("target_member") or member_name)

    result = _call(block_input, action)
    failure = block_failed(result)
    if failure:
        return refuse("team block refused: %s" % failure)

    answer = _answer(result)
    members = answer.get("members") if isinstance(answer.get("members"), list) else []
    resolved_team = text(answer.get("team_id") or answer.get("id") or team_id)
    invitation = text(answer.get("token") or answer.get("invitation_token"))
    created = bool(answer.get("created"))
    invited = bool(answer.get("invited"))
    updated = bool(answer.get("updated"))

    record = {
        "id": payload.get("id"),
        "member_name": member_name,
        "member_role": product_role,
        "block_role": block_role,
        "target_member": text(payload.get("target_member") or member_name),
        "email": email,
        "team_name": team_name,
        "team_id": resolved_team,
        "team_action": action,
        "created": created,
        "invited": invited,
        "updated": updated,
        "invitation_token": invitation,
        "member_count": len(members),
        "authority_label": "layer 1: certified",
    }
    _ = json
    return ok(record)
