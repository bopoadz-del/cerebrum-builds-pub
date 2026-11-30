"""Search across the operator's own records; remote search is optional."""

from __future__ import annotations

from typing import Any, Dict

from app import retrieval, tenancy
from app.actions._support import refusal, success
from app.dispatch import block_failed, execute

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "search"
ENTITY = "search"
BLOCK_IDS = ["search"]
BLOCK_DEFAULT_ACTIONS = {"search": None}


def handle(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(payload or {})
    query = str(data.get("query") or data.get("reference") or "")
    if not query:
        return success(CAPABILITY_ID, data, query="", result_count=0, top_result=None, hits=[])
    answer = execute("search", {"query": query, "max_results": 10}, action=None)
    if block_failed(answer):
        return refusal(CAPABILITY_ID, str(answer.get("error") or "search refused"))
    unavailable = answer.get("error_kind") == "unavailable" or answer.get("status") == "unavailable"
    tenant = tenancy.current_tenant() or tenancy.DEFAULT_TENANT
    hits = retrieval.search(tenant, query) if unavailable else []
    result = success(
        CAPABILITY_ID, data,
        query=query,
        result_count=len(hits),
        top_result=(hits[0]["excerpt"] if hits else None),
        hits=hits,
    )
    if unavailable:
        result["blocks_unavailable"] = ["search"]
        result["settings"] = ["SEARCH_PROVIDER"]
    return result
