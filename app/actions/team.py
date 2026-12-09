"""Team: the office team, its members and their roles.

SCOPE
  READS  the request payload
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a team for another tenant, a slug collision accepted silently
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from app.dispatch import execute, ok, refusal

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "team"
ENTITY = "team"
BLOCK_IDS = ["team"]


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return slug or "team"


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    user_id = str(data.get("user_id") or "").strip()
    name = str(data.get("name") or "").strip()
    if not user_id or not name:
        return {"ok": True, "record": dict(data), "awaiting_input": True}
    slug = _slug(data.get("slug") or name)
    created = execute(
        "team",
        {
            "user_id": user_id,
            "name": name,
            "slug": slug,
            "plan": data.get("plan") or "free",
        },
        action="create_team",
    )
    if not ok(created) or created.get("error"):
        existing = execute("team", {"user_id": user_id}, action="list_teams")
        teams = (existing or {}).get("teams") if isinstance(existing, dict) else None
        match = None
        for item in teams or []:
            if str(item.get("slug")) == slug:
                match = item
                break
        if match is None:
            return {"ok": False, "error": refusal(created), "block": "team"}
        created = match
    record = {
        "user_id": user_id,
        "name": name,
        "slug": slug,
        "plan": data.get("plan") or "free",
        "role": data.get("role") or "owner",
    }
    return {"ok": True, "record": record, "team": created}
