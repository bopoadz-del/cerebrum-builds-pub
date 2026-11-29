"""Search capability: run one query through the mock search provider.

Distinct behaviour: a blank query is refused before dispatch (an empty search
would return an arbitrary slice of the index and look like a real answer), and
the record keeps the ranked result titles the provider returned alongside a
count, so the stored row can be compared against a later run.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from app import formulas, money_settings
from app.dispatch import execute

AUTHORED_BY = "codewhale exec"

CAPABILITY_ID = "search"
ENTITY = "search"
BLOCK_IDS = ["search"]
BLOCK_DEFAULT_ACTIONS = {"search": "search"}

_BLOCK = BLOCK_IDS[0]
_PROVIDER = "mock"
_DEFAULT_QUERY = "delivery services"


def _refusal(reason: Any) -> Dict[str, Any]:
    text = str(reason or "block refused").strip() or "block refused"
    return {"ok": False, "error": "%s: %s" % (_BLOCK, text[:300])}


def _block_error(result: Any) -> str:
    if not isinstance(result, dict):
        return "block returned no result"
    if result.get("ok") is False:
        return str(result.get("error") or "block refused")
    status = str(result.get("status") or "").lower()
    if status in ("error", "failed", "failure"):
        return str(result.get("error") or result.get("detail") or "status " + status)
    if not status and result.get("error"):
        return str(result.get("error"))
    return ""


def _items(result: Dict[str, Any]) -> List[Any]:
    for key in ("results", "items", "hits", "documents"):
        value = result.get(key)
        if isinstance(value, list):
            return value
    return []


def handle(payload: dict) -> dict:
    data = dict(payload or {})
    reference = str(data.get("reference") or "record")

    if "query" in data and not str(data.get("query") or "").strip():
        return _refusal("query is empty; refusing to search with no terms")
    query = str(data.get("query") or "").strip() or _DEFAULT_QUERY

    try:
        result = execute(_BLOCK, {"query": query, "provider": _PROVIDER})
    except Exception as exc:  # noqa: BLE001
        return _refusal(exc)

    problem = _block_error(result)
    if problem:
        return _refusal(problem)

    items = _items(result)
    titles = [
        str(item.get("title") or item.get("name") or item.get("id") or item)
        if isinstance(item, dict)
        else str(item)
        for item in items
    ]

    # A priced selection (suburb/date + service price) carries its quote
    # preview only when it was produced by the formula registry; the search
    # path never synthesises a computed number inline.
    quote: Any = None
    quote_provenance: Any = None
    if data.get("price_aud") not in (None, ""):
        try:
            quote_result = formulas.evaluate(
                "price_line",
                {
                    "unit_price": str(data.get("price_aud")),
                    "quantity": str(data.get("quantity") or 1),
                    "currency": str(data.get("currency") or money_settings.currency()),
                },
            )
        except Exception as exc:  # noqa: BLE001 -- a formula refusal is data
            return {"ok": False, "error": "price_line: %s" % (str(exc)[:300],)}
        quote = quote_result["outputs"]
        quote_provenance = formulas.provenance(quote_result)

    record: Dict[str, Any] = {
        "reference": reference,
        "status": str(data.get("status") or "open"),
        "query": query,
        "provider": str(result.get("provider") or _PROVIDER),
        "results": json.dumps(titles, sort_keys=True),
        "result_count": len(titles),
        "has_results": bool(titles),
        "quote_preview": quote,
    }
    if quote_provenance is not None:
        record["formula"] = quote_provenance
    return {
        "ok": True,
        "record": record,
        "formula": quote_provenance,
        "result": {"results": titles, "quote_preview": quote},
    }
