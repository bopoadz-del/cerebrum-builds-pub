"""Grounded Q&A assistant routes: questions, stored turns, administrator AI status and probe."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query, Request

from .. import ai, audit, rbac
from ..auth import get_identity, read_json
from ..errors import require_fields
from ..store import store

router = APIRouter()


def _reply(outcome: dict[str, Any]) -> dict[str, Any]:
    return {
        "answer": outcome.get("answer") or "", "sources": outcome.get("sources") or [],
        "removed": outcome.get("removed") or [], "ai_connected": bool(outcome.get("ai_connected")),
        "status": outcome.get("status") or "ok", "reason": outcome.get("reason"),
        "turn_id": outcome.get("turn_id"),
    }


@router.post("/api/projects/{project_id}/assistant/questions")
async def ask_question(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["question"])
    rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    key = data.get("idempotency_key")
    if key:
        existing = ai.existing_turn(identity.customer_id, key)
        if existing is not None:
            if existing.get("_turn", {}).get("project_id") == project_id:
                return _reply(existing)
    outcome = ai.ask(identity.customer_id, project_id, identity.user_id,
                     identity.name or identity.email, data["question"].strip())
    turn = ai.record_turn(identity.customer_id, project_id, identity.user_id, data["question"].strip(), outcome, key)
    audit.log(identity, "assistant.question_answered", resource_type="assistant_turn", resource_id=turn["turn_id"],
              project_id=project_id, category="assistant",
              details={"status": outcome.get("status"), "ai_connected": bool(outcome.get("ai_connected")),
                       "sources": len(outcome.get("sources") or []), "removed": len(outcome.get("removed") or [])})
    return _reply(turn)


@router.get("/api/projects/{project_id}/assistant/turns")
async def list_turns(project_id: str, request: Request, limit: int = Query(20)) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    limit = max(1, min(int(limit or 20), 200))
    rows = store().read("assistant_turns", {"customer_id": identity.customer_id, "project_id": project_id}, order="created_at")
    rows = rows[-limit:]
    turns = [ai.turn_view(r) for r in rows]
    return {"turns": turns, "count": len(turns)}


@router.get("/api/admin/ai/status")
async def admin_ai_status(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    return ai.status_for_admin(identity.customer_id or "")


@router.post("/api/admin/ai/test")
async def admin_ai_test(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_admin(identity)
    data = await read_json(request)
    require_fields(data, ["probe"])
    result = ai.probe_admin(identity.customer_id or "", identity.user_id, data["probe"])
    audit.log(identity, "admin.ai_probe", resource_type="assistant", category="admin",
              details={"connected": bool(result.get("connected")), "status": result.get("status")})
    return result
