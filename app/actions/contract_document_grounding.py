"""Contract document and BOQ grounding.

SCOPE
READS:  caller input (document text, clause text).
WRITES: caller output only (the HTTP route persists the content-addressed
        record; an ingested document is never edited in place).
NEVER:  store writes from the handler, seeded corpora, invented citations,
        network model calls.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from app.actions._support import as_json, ok, refuse, text
from app.llm import answer_from_sources
from app.retrieval import content_hash, split_clauses

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "contract_document_grounding"
ENTITY = "contract_document_grounding"
BLOCK_IDS = []


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("grounding_action") or "ingest")
    if action not in ("ingest", "query"):
        return refuse("unknown grounding action: %s" % action)

    if action == "query":
        question = text(payload.get("answer") or payload.get("clause_reference") or "")
        clauses = as_json(payload.get("extracted_clauses"), [])
        if not isinstance(clauses, list):
            clauses = []
        reply = answer_from_sources(question, clauses)
        record = {
            "id": payload.get("id"),
            "document_id": text(payload.get("document_id")),
            "document_type": text(payload.get("document_type") or "conditions_of_contract"),
            "filename": text(payload.get("filename")),
            "source_text": text(payload.get("source_text")),
            "content_hash": text(payload.get("content_hash")),
            "clause_reference": text(payload.get("clause_reference")),
            "clause_text": text(payload.get("clause_text")),
            "answer": reply["answer"],
            "extracted_clauses": json.dumps(reply["citations"], sort_keys=True),
            "grounding_action": action,
            "authority_label": reply["authority_label"],
        }
        return ok(record)

    source = text(payload.get("source_text") or payload.get("clause_text") or "")
    digest = content_hash(source.encode("utf-8"))
    clauses = split_clauses(source)
    extracted = [
        {
            "clause_reference": clause["clause_reference"],
            "clause_text": clause["clause_text"],
            "source_document_id": digest,
            "authority_label": "layer 2: documents",
        }
        for clause in clauses
    ]
    first = extracted[0] if extracted else {"clause_reference": "", "clause_text": ""}

    record = {
        "id": payload.get("id"),
        "document_id": text(payload.get("document_id")) or digest,
        "document_type": text(payload.get("document_type") or "conditions_of_contract"),
        "filename": text(payload.get("filename")),
        "source_text": source,
        "content_hash": digest,
        "clause_reference": text(payload.get("clause_reference")) or first["clause_reference"],
        "clause_text": text(payload.get("clause_text")) or first["clause_text"],
        "answer": text(payload.get("answer")),
        "extracted_clauses": json.dumps(extracted, sort_keys=True),
        "grounding_action": action,
        "authority_label": "layer 2: documents",
    }
    _ = _now
    return ok(record)
