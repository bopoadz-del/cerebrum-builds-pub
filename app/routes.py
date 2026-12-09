"""HTTP surface over the capability handlers.

Every /v1 route requires a bearer token and resolves exactly one tenant from
it. Validation is fail-closed: a missing required field or a value outside a
declared vocabulary is refused with 422 *as data* (field, reason, allowed
values) so the caller can correct it. Persistence is the route's job, under
the caller's tenant -- handlers never touch the store.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import typing
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import llm, retrieval, store
from app.models import MODELS
from app.tenancy import AuthError, resolve_tenant

router = APIRouter()
ROOT = Path(__file__).resolve().parents[1]

ROUTE_ENTITIES: Dict[str, str] = {cap: cls.ENTITY for cap, cls in MODELS.items()}

CAPABILITY_NAMES = {
    "customer_records": "Customer records",
    "booking_management": "Bookings",
    "contractor_roster": "Contractor roster",
    "office_dispatch_view": "Office dispatch",
    "quotes_and_invoices": "Quotes and invoices",
    "contractor_field_view": "Contractor field view",
    "claim_pool_mode_optional": "Claim pool (optional)",
    "document_upload_and_price_list": "Documents and price list",
}

JOBS = [
    {"kernel": "COLLECTOR", "title": "Binding surveyor", "agent": "collector",
     "mandate": "Survey the block Store and record what is present.",
     "http_routes": ["/v1/catalog", "/v1/capabilities"]},
    {"kernel": "CLONER", "title": "Block stocker", "agent": "cloner",
     "mandate": "Pin verified blocks into the product tree.",
     "http_routes": ["/v1/inventory"]},
    {"kernel": "WRITER", "title": "Platform manufacturer", "agent": "writer",
     "mandate": "Manufacture the governed product from the brief.",
     "http_routes": ["/v1/capabilities"]},
    {"kernel": "TESTER", "title": "Acceptance inspector", "agent": "tester",
     "mandate": "Run the product gates and report typed findings.",
     "http_routes": ["/v1/gates"]},
    {"kernel": "STORE_MANAGER", "title": "Store registrar", "agent": "store_manager",
     "mandate": "Register provenance for what the product ships.",
     "http_routes": ["/v1/provenance"]},
]


class TenantRepo:
    """The tenant-scoped view a handler may read (never write)."""

    def __init__(self, tenant_id: str) -> None:
        self.tenant_id = tenant_id

    def find_customer(self, identity: Dict[str, str]) -> Optional[Dict[str, Any]]:
        # A repeat customer is recognised by the contact details or the
        # service address an enquiry supplies, in that order of strength.
        for key in ("email", "phone", "service_address"):
            value = (identity or {}).get(key)
            if not value:
                continue
            found = store.find_one("customer_records", {key: value}, self.tenant_id)
            if found:
                return found
        return None

    def documents(self) -> List[Dict[str, Any]]:
        from app.retrieval import chunk_text

        out: List[Dict[str, Any]] = []
        for row in store.list_all("document_upload_and_price_list", self.tenant_id):
            content = row.get("content")
            if not content:
                continue
            out.append({
                "document_id": row.get("document_id"),
                "filename": row.get("filename"),
                "chunks": chunk_text(str(content)),
            })
        return out

    def contractors(self) -> List[Dict[str, Any]]:
        return store.list_all("contractor_roster", self.tenant_id)

    def contractor(self, contractor_id: Any) -> Optional[Dict[str, Any]]:
        row = store.get("contractor_roster", contractor_id, self.tenant_id)
        if row is not None:
            return row
        return store.find_one(
            "contractor_roster", {"full_name": contractor_id}, self.tenant_id
        )

    def dispatches(self, contractor_id: Any = None) -> List[Dict[str, Any]]:
        rows = store.list_all("office_dispatch_view", self.tenant_id)
        if contractor_id in (None, ""):
            return rows
        return [row for row in rows if str(row.get("contractor_id")) == str(contractor_id)]

    def bookings(self, contractor_id: Any = None) -> List[Dict[str, Any]]:
        rows = store.list_all("booking_management", self.tenant_id)
        if contractor_id in (None, ""):
            return rows
        return [row for row in rows if str(row.get("contractor_id")) == str(contractor_id)]

    def customer(self, customer_id: Any) -> Optional[Dict[str, Any]]:
        if customer_id in (None, ""):
            return None
        return store.get("customer_records", customer_id, self.tenant_id)

    def claim_offers(self, booking_id: Any = None) -> List[Dict[str, Any]]:
        rows = store.list_all("claim_pool_mode_optional", self.tenant_id)
        if booking_id in (None, ""):
            return rows
        return [row for row in rows if str(row.get("booking_id")) == str(booking_id)]


def _principal(request: Request) -> Tuple[Any, Optional[JSONResponse]]:
    try:
        return resolve_tenant(request.headers), None
    except AuthError as exc:
        return None, JSONResponse(status_code=401, content={"ok": False, "error": str(exc)})


def _rejection(field: str, reason: str, message: str,
               allowed: Optional[List[Any]] = None) -> JSONResponse:
    headers = {"X-Rejected-Field": json.dumps(field), "X-Rejection-Reason": reason}
    if allowed is not None:
        headers["X-Allowed-Values"] = json.dumps(allowed)
    return JSONResponse(
        status_code=422,
        content={"ok": False, "error": message, "rejected_field": field,
                 "rejection_reason": reason, "allowed_values": allowed},
        headers=headers,
    )


def _field_types(cls) -> Dict[str, str]:
    try:
        hints = typing.get_type_hints(cls)
    except Exception:
        hints = {}
    kinds = {int: "int", float: "float", bool: "bool", str: "str"}
    return {name: kinds.get(hints.get(name, str), "str") for name in getattr(cls, "FIELDS", [])}


def _validate(cap: str, payload: Any) -> Optional[JSONResponse]:
    if not isinstance(payload, dict):
        return _rejection("body", "not_an_object", "the request body must be a JSON object")
    if "action" in payload:
        return _rejection("action", "reserved_field",
                          "action is a reserved keyword; pass it as the operation, not in the payload")
    cls = MODELS[cap]
    for name in getattr(cls, "FIELDS", []):
        rules = (getattr(cls, "CONSTRAINTS", {}) or {}).get(name) or {}
        value = payload.get(name)
        if rules.get("required") and (value is None or (isinstance(value, str) and not value.strip())):
            return _rejection(name, "missing_required", "%s is required" % name)
        allowed = rules.get("allowed_values")
        if allowed and value is not None and value not in allowed:
            return _rejection(name, "not_allowed",
                              "%s must be one of: %s" % (name, ", ".join(str(v) for v in allowed)),
                              list(allowed))
    return None


def _capability_items() -> List[Dict[str, Any]]:
    items = []
    for cap, cls in MODELS.items():
        constraints = dict(getattr(cls, "CONSTRAINTS", {}) or {})
        types = _field_types(cls)
        fields = []
        for name in cls.FIELDS:
            rules = dict(constraints.get(name) or {})
            item = {"name": name, "type": types.get(name, "str"),
                    "required": bool(rules.get("required"))}
            if rules.get("type") in ("money", "quantity"):
                item["semantic_type"] = rules["type"]
            if rules.get("allowed_values"):
                item["allowed_values"] = list(rules["allowed_values"])
            if rules.get("format"):
                item["format"] = rules["format"]
            fields.append(item)
        items.append({
            "id": cap,
            "capability_id": cap,
            "name": CAPABILITY_NAMES.get(cap, cap.replace("_", " ").title()),
            "entity": cls.ENTITY,
            "fields": fields,
            "money_fields": list(getattr(cls, "MONEY_FIELDS", []) or []),
            "quantity_fields": list(getattr(cls, "QUANTITY_FIELDS", []) or []),
        })
    return items


@router.get("/v1/jobs")
def list_jobs(request: Request):
    _, error = _principal(request)
    if error:
        return error
    return {"kernel": "WRITER", "jobs": JOBS}


@router.get("/v1/catalog")
def catalog(request: Request):
    _, error = _principal(request)
    if error:
        return error
    return {"kernel": "COLLECTOR", "blocks": sorted(ROUTE_ENTITIES), "routes": list(ROUTE_ENTITIES)}


@router.get("/v1/inventory")
def inventory(request: Request):
    _, error = _principal(request)
    if error:
        return error
    try:
        lock = json.loads((ROOT / "blocks.lock.json").read_text(encoding="utf-8"))
    except OSError:
        lock = {}
    return {"kernel": "CLONER", "lock": lock, "capabilities": list(ROUTE_ENTITIES)}


@router.get("/v1/capabilities")
def capabilities(request: Request):
    _, error = _principal(request)
    if error:
        return error
    return {"items": _capability_items()}


@router.get("/v1/gates")
def gates(request: Request):
    _, error = _principal(request)
    if error:
        return error
    return {"kernel": "TESTER", "runs_over_http": False,
            "gates": ["CODE", "WRITER", "PRODUCT", "STORE"]}


@router.get("/v1/provenance")
def provenance(request: Request):
    _, error = _principal(request)
    if error:
        return error
    return {"kernel": "STORE_MANAGER",
            "provenance": "docs/provenance/provenance.json",
            "entities": ROUTE_ENTITIES}


# --------------------------------------------------------------------------
# Document retrieval (RAG) over the tenant's own uploaded price lists and
# procedure files.  The index is empty until the business supplies a
# document: nothing is seeded, every answer cites its source document id and
# line range, and every answer carries the authority label of the layer it
# came from.
# --------------------------------------------------------------------------

DOCUMENT_CAPABILITY = "document_upload_and_price_list"
DOCUMENT_ENTITY = MODELS[DOCUMENT_CAPABILITY].ENTITY


def _tenant_documents(tenant_id: str) -> List[Dict[str, Any]]:
    documents: List[Dict[str, Any]] = []
    for row in store.list_all(DOCUMENT_ENTITY, tenant_id):
        content = row.get("content")
        if not content:
            continue
        documents.append({
            "document_id": row.get("document_id"),
            "filename": row.get("filename"),
            "record_id": row.get("id"),
            "chunks": retrieval.chunk_text(str(content)),
        })
    return documents


def _rag_answer(question: str, tenant_id: str) -> Dict[str, Any]:
    documents = _tenant_documents(tenant_id)
    hits = retrieval.search(question, documents) if question.strip() else []
    answer = llm.answer(question, hits)
    return {
        "ok": True,
        "question": question,
        "answer": answer.get("answer"),
        "reason": answer.get("reason"),
        "sources": answer.get("sources") or [],
        "authority": answer.get("authority"),
        "indexed_documents": len(documents),
        "hits": len(hits),
    }


@router.post("/v1/rag/ingest")
async def rag_ingest(request: Request):
    principal, error = _principal(request)
    if error:
        return error
    try:
        body = await request.json()
    except Exception:
        return _rejection("body", "invalid_json", "the request body must be valid JSON")
    if not isinstance(body, dict):
        return _rejection("body", "not_an_object", "the request body must be a JSON object")
    content = body.get("content")
    if not isinstance(content, str) or not content.strip():
        return _rejection("content", "missing_required", "content is required")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    existing = store.find_one(DOCUMENT_ENTITY, {"document_id": digest}, principal.tenant_id)
    if existing is not None:
        # Content addressing: the same bytes are the same immutable document.
        return {"ok": True, "immutable": True, "reused": True, "document_id": digest,
                "record": existing, "id": existing.get("id"),
                "chunks": existing.get("chunk_count")}
    chunks = retrieval.chunk_text(content)
    record = {
        "filename": body.get("filename") or ("upload-" + digest[:12]),
        "content_type": body.get("content_type") or "text/plain",
        "content": content,
        "question": body.get("question"),
        "document_id": digest,
        "chunk_count": len(chunks),
    }
    saved = store.save(DOCUMENT_ENTITY, record, principal.tenant_id)
    return {"ok": True, "immutable": True, "reused": False, "document_id": digest,
            "record": saved, "id": saved.get("id"), "chunks": len(chunks)}


@router.get("/v1/rag/documents")
def rag_documents(request: Request):
    principal, error = _principal(request)
    if error:
        return error
    rows = store.list_all(DOCUMENT_ENTITY, principal.tenant_id)
    items = [{"id": row.get("id"), "document_id": row.get("document_id"),
              "filename": row.get("filename"),
              "content_type": row.get("content_type"),
              "chunk_count": row.get("chunk_count")}
             for row in rows if row.get("content")]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/v1/rag/documents/{document_id}")
def rag_document(document_id: str, request: Request):
    principal, error = _principal(request)
    if error:
        return error
    row = store.find_one(DOCUMENT_ENTITY, {"document_id": document_id}, principal.tenant_id)
    if row is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "not found"})
    chunks = retrieval.chunk_text(str(row.get("content") or ""))
    return {"ok": True, "record": row, "id": row.get("id"),
            "document_id": row.get("document_id"),
            "chunks": [{"line_start": chunk.get("line_start"),
                        "line_end": chunk.get("line_end"),
                        "text": chunk.get("text")} for chunk in chunks],
            "immutable": True}


@router.post("/v1/rag/query")
async def rag_query(request: Request):
    principal, error = _principal(request)
    if error:
        return error
    try:
        body = await request.json()
    except Exception:
        return _rejection("body", "invalid_json", "the request body must be valid JSON")
    if not isinstance(body, dict):
        return _rejection("body", "not_an_object", "the request body must be a JSON object")
    question = str(body.get("question") or body.get("q") or "").strip()
    if not question:
        return _rejection("question", "missing_required", "question is required")
    return _rag_answer(question, principal.tenant_id)


@router.get("/v1/rag/query")
def rag_query_get(request: Request, q: str = ""):
    principal, error = _principal(request)
    if error:
        return error
    question = str(q or "").strip()
    if not question:
        return _rejection("question", "missing_required", "question is required")
    return _rag_answer(question, principal.tenant_id)


@router.post("/v1/{capability_id}")
async def create_record(capability_id: str, request: Request):
    principal, error = _principal(request)
    if error:
        return error
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    try:
        payload = await request.json()
    except Exception:
        return _rejection("body", "invalid_json", "the request body must be valid JSON")
    invalid = _validate(capability_id, payload)
    if invalid is not None:
        return invalid
    module = importlib.import_module("app.actions." + capability_id.replace("-", "_"))
    try:
        result = module.handle(payload, repo=TenantRepo(principal.tenant_id))
    except Exception:
        import traceback
        traceback.print_exc()
        raise
    if not isinstance(result, dict) or result.get("ok") is False:
        result = result if isinstance(result, dict) else {"ok": False, "error": "handler failed"}
        return JSONResponse(status_code=200, content={**result, "ok": False})
    cls = MODELS[capability_id]
    if result.get("matched_id"):
        existing = store.get(capability_id, str(result["matched_id"]), principal.tenant_id)
        if existing:
            # A repeat enquiry is recognised, not duplicated -- but the new
            # enquiry's details are not thrown away: fields the record lacks
            # are filled, and a new note is appended to the old one.
            updates = {}
            for name in cls.FIELDS:
                supplied = payload.get(name)
                if supplied in (None, ""):
                    continue
                current = existing.get(name)
                if name == "notes":
                    if str(supplied) != str(current or ""):
                        updates["notes"] = ((str(current).strip() + " | ")
                                            if current else "") + str(supplied)
                elif current in (None, ""):
                    updates[name] = supplied
            if updates:
                existing = store.update(cls.ENTITY, existing.get("id"),
                                        updates, principal.tenant_id) or existing
            return {"ok": True, "record": existing, "stored": existing,
                    "id": existing.get("id"), "repeat_customer": True}
    hand_record = result.get("record") if isinstance(result.get("record"), dict) else {}
    record = {name: hand_record.get(name, payload.get(name)) for name in cls.FIELDS}
    saved = store.save(cls.ENTITY, record, principal.tenant_id)
    envelope = {key: value for key, value in result.items()
                if key not in ("record", "ok", "matched_id")}
    envelope.update({"ok": True, "record": saved, "stored": saved, "id": saved.get("id")})
    return envelope


@router.get("/v1/{capability_id}")
def list_records(capability_id: str, request: Request):
    principal, error = _principal(request)
    if error:
        return error
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    entity = MODELS[capability_id].ENTITY
    rows = store.list_all(entity, principal.tenant_id)
    answer = {"ok": True, "items": rows, "total": len(rows), "entity": entity}
    if capability_id == "office_dispatch_view":
        # The board is a view over bookings, customers and dispatch rows, not
        # a second table: GET answers the list of incoming and upcoming jobs
        # the dispatcher works from.
        module = importlib.import_module("app.actions.office_dispatch_view")
        board = module._board(TenantRepo(principal.tenant_id))
        answer["board"] = board
        answer["incoming"] = [row for row in board if row["stage"] == "intake"]
        answer["upcoming"] = [row for row in board
                              if row["stage"] in ("scheduled", "on_site")]
        answer["closed"] = [row for row in board if row["stage"] == "closed"]
        answer["board_size"] = len(board)
    return answer


@router.get("/v1/{capability_id}/{record_id}")
def read_record(capability_id: str, record_id: str, request: Request):
    principal, error = _principal(request)
    if error:
        return error
    if capability_id not in MODELS:
        return JSONResponse(status_code=404, content={"ok": False, "error": "unknown capability"})
    entity = MODELS[capability_id].ENTITY
    row = store.get(entity, record_id, principal.tenant_id)
    if row is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "not found"})
    return {"ok": True, "record": row, "id": row.get("id")}
