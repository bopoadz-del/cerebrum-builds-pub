"""Chat route and adapter over the chat block.

The question is searched against the signed-in viewer's own vector_search collection
(owner: the whole tenant; renter: only their own records). The passages that come back from
that collection are the only sources offered to the model and the only records the reply can
cite. The chat block is called with use_rag=true, the viewer's own collection as project_id
and the tenant from sign-in; its system prompt carries the product's general formulas and
the citation and I-do-not-know instructions. When the provider credential is absent or the
call fails, or no passage supports an answer and no general formula applies, the route
answers 200 with "I do not know" and known false, never the nearest thing and never a 500.
"""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter, Depends

from . import auth, chat_index, config, money, scope, validation
from factory_stamped import store_blocks
from .scope import Viewer

router = APIRouter()

IDK = (
    "I do not know. I can answer questions about which machines are out on hire, when a machine "
    "is next due for service, where a machine is, and what is owed on an invoice."
)

FORMULA_WORDS = ("gst", "tax", "formula", "rental hours", "rental_hours", "daily quantity", "weekly quantity",
                 "calculate", "calculation", "subtotal", "rounding", "per cent", "percent")

_REF_TOKEN = re.compile(r"\b[A-Z]{2,}(?:-[A-Za-z0-9]+)+\b|\b[A-Za-z]{1,5}-[A-Za-z0-9-]*\d[A-Za-z0-9-]*\b")


def _mentioned_refs(question: str) -> list[str]:
    """Reference-like tokens a user typed (fleet refs, contract numbers, invoice numbers, booking ids)."""
    found: list[str] = []
    for match in _REF_TOKEN.findall(question):
        token = match.strip(".,;:()[]").upper()
        if any(ch.isdigit() for ch in token) and any(ch.isalpha() for ch in token):
            if token not in found:
                found.append(token)
    return found


def _filter_by_mentioned_refs(passages: list[dict[str, Any]], question: str) -> list[dict[str, Any]]:
    """A passage that does not contain a reference the user named is not evidence for that reference."""
    refs = _mentioned_refs(question)
    if not refs:
        return passages
    kept = []
    for result in passages:
        meta = result.get("metadata") or {}
        haystack = " ".join(str(x or "") for x in (meta.get("reference"), result.get("text"), result.get("id"))).upper()
        if all(ref in haystack for ref in refs):
            kept.append(result)
    return kept


def _tax_line() -> str:
    try:
        rate = money.tax_rate()
        return f"GST = subtotal * PLATFORM_TAX_RATE (currently {format(rate, 'f')}); total = subtotal + GST"
    except Exception:
        return "GST = subtotal * PLATFORM_TAX_RATE (read at call time); total = subtotal + GST"


def system_prompt() -> str:
    try:
        currency = money.currency()
    except Exception:
        currency = "the configured platform currency"
    return (
        "You are the Fleet101 assistant for a construction machine hire business. "
        "Answer ONLY from the passages supplied from this signed-in customer's own records and from the "
        "general formulas below. Cite the record references (fleet_ref, contract_number, invoice_number) and "
        "record ids you used. Never invent records, figures or parties, and never use the nearest record in "
        f"place of the answer. All amounts are in {currency}. Payments are only recorded; Fleet101 moves no money.\n\n"
        "GENERAL FORMULAS built into Fleet101:\n"
        "- rental_hours = (end - start) in hours, rounded half-up to 2 decimal places\n"
        "- daily quantity = max(1, ceil(rental_hours / 24))\n"
        "- weekly quantity = max(1, ceil(rental_hours / 168))\n"
        f"- {_tax_line()}\n\n"
        "If the supplied passages do not support an answer and no general formula applies, answer exactly "
        "'I do not know' and list what can be asked: which machines are out on hire, when a machine is next due "
        "for service, where a machine is, and what is owed on an invoice."
    )


def _looks_like_formula(question: str) -> bool:
    lowered = question.lower()
    return any(word in lowered for word in FORMULA_WORDS)


def _sources_from(passages: list[dict[str, Any]], tenant_id: str, viewer: Viewer) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for result in passages:
        meta = result.get("metadata") or {}
        if meta.get("tenant_id") != tenant_id or meta.get("viewer_key") != viewer.user_id:
            continue
        key = (str(meta.get("record_type")), str(meta.get("record_id")))
        if key in seen:
            continue
        seen.add(key)
        sources.append({
            "record_type": meta.get("record_type"), "record_id": meta.get("record_id"),
            "reference": meta.get("reference"), "score": result.get("score"),
            "passage_id": result.get("id"),
        })
    return sources


def _prompt_with_passages(question: str, passages: list[dict[str, Any]]) -> str:
    if not passages:
        return question + "\n\n(No passage from this customer's own records matched the question.)"
    lines = ["", "", "Passages from this customer's own records (cite the reference and record id):"]
    for i, result in enumerate(passages, start=1):
        meta = result.get("metadata") or {}
        lines.append(f"[{i}] ({meta.get('record_type')} id {meta.get('record_id')}, reference {meta.get('reference')}) {result.get('text')}")
    return question + "\n".join(lines)


@router.post("/chat/ask")
def ask_chat(viewer: Viewer = Depends(auth.require_viewer), body: dict[str, Any] = Depends(validation.json_body)) -> dict[str, Any]:
    scope.require_any(viewer, "chat.ask")
    validation.require_fields(body, ["question"])
    question = validation.need_str(body.get("question"), "question", max_len=2000)

    passages: list[dict[str, Any]] = []
    search_error = None
    try:
        passages = chat_index.search(viewer.tenant_id, viewer, question, k=5)
    except Exception as exc:
        search_error = str(exc)
        passages = []
    passages = _filter_by_mentioned_refs(passages, question)
    sources = _sources_from(passages, viewer.tenant_id, viewer)
    prompt = _prompt_with_passages(question, passages)
    project = chat_index.collection_name(viewer.tenant_id, viewer.user_id)
    # KIMI_API_KEY (config) and MOONSHOT_API_KEY are handed to the chat block through the environment.
    # When neither is present we do not call the provider at all: the answer is I do not know, known false.
    if not config.kimi_api_key() and not (os.getenv("MOONSHOT_API_KEY") or "").strip():
        note = "the chat provider is not configured: KIMI_API_KEY is not set"
        if passages:
            note = f"{len(passages)} passage(s) matched, but {note}"
        return {"answer": IDK, "sources": [], "searched_by": ["words"], "search_note": note, "known": False}
    try:
        out = store_blocks.run(
            "chat", input={"text": prompt}, use_rag=True, project_id=project,
            tenant_id=viewer.tenant_id, rag_k=5, system_prompt=system_prompt(),
        )
    except Exception as exc:
        out = {"status": "error", "error": str(exc)}
    if isinstance(out, dict) and out.get("status") == "error":
        search_note = "the chat provider is unavailable (KIMI_API_KEY is not configured or the call failed)"
        if passages:
            search_note = f"{len(passages)} passage(s) matched, but {search_note}"
        return {
            "answer": IDK, "sources": [], "searched_by": ["words"], "search_note": search_note, "known": False,
        }
    if not isinstance(out, dict):
        return {"answer": IDK, "sources": [], "searched_by": ["words"], "search_note": "the chat provider gave no answer", "known": False}
    text = out.get("text")
    if not isinstance(text, str) or not text.strip():
        return {"answer": IDK, "sources": [], "searched_by": ["words"], "search_note": "the chat provider gave no answer", "known": False}
    answer = text.strip()
    model_says_idk = answer.lower().startswith("i do not know")
    formula_question = _looks_like_formula(question)
    if model_says_idk or (not sources and not formula_question):
        note = f"{len(passages)} passage(s) matched but did not support an answer" if passages else "no passage in your own records matched the question"
        return {"answer": IDK, "sources": [], "searched_by": ["words"], "search_note": note, "known": False}
    used_sources = sources if sources else []
    if passages:
        note = f"searched your own records by words: {len(passages)} passage(s) matched"
    elif formula_question:
        note = "no record passage was needed: answered from Fleet101's general formulas"
    else:
        note = "no passage in your own records matched the question"
    if search_error:
        note = f"{note}; search warning: {search_error}"
    return {
        "answer": answer, "sources": used_sources, "searched_by": ["words"],
        "search_note": note, "known": True,
    }
