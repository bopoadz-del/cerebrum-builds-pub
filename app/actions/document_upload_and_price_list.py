"""Document upload slot: a price list, service menu or procedures file.

The index is empty until the customer supplies a document. Uploaded content
is content-addressed (sha256 of its bytes) and immutable; a corrected file is
a new version with a new id. Questions are answered extractively from the
uploaded text, each answer carrying its source document id and line range.

SCOPE
  READS  the request payload, the tenant's uploaded documents
  WRITES the response only (the route persists it for the caller's tenant)
  NEVER  a seeded corpus, an answer without its source, an in-place edit
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional

from app import llm, retrieval

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "document_upload_and_price_list"
ENTITY = "document_upload_and_price_list"
BLOCK_IDS = []


# A priced line names a service and a money amount on the same line. The
# currency marker is required so arbitrary numbers ("3 rooms", "2 flights")
# are never read as prices.
_PRICE_LINE = re.compile(
    r"^(?P<label>[^$]{2,}?)\s*(?P<currency>\$|AUD|USD|GBP|EUR|NZD)\s*"
    r"(?P<amount>\d+(?:[.,]\d{1,2})?)\s*(?P<per>per\s+[a-z]+|each)?\s*$",
    re.IGNORECASE,
)


def _price_items(chunks: List[Dict[str, Any]], document_id: Any,
                 filename: Any) -> List[Dict[str, Any]]:
    """Priced lines the operator can quote from, each with its line range."""
    items: List[Dict[str, Any]] = []
    for chunk in chunks:
        text = str(chunk.get("text") or "")
        for offset, line in enumerate(text.splitlines()):
            match = _PRICE_LINE.match(line.strip())
            if not match:
                continue
            amount = float(match.group("amount").replace(",", "."))
            items.append({
                "label": match.group("label").strip(" .:-\t"),
                "amount": amount,
                "currency_marker": match.group("currency").upper(),
                "unit": (match.group("per") or "").strip().lower() or "job",
                "document_id": document_id,
                "filename": filename,
                "line_start": int(chunk.get("line_start") or 1) + offset,
                "line_end": int(chunk.get("line_start") or 1) + offset,
            })
    return items


def _documents(repo: Any, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if repo is not None:
        try:
            return list(repo.documents())
        except Exception:
            return []
    content = str(payload.get("content") or "")
    if not content:
        return []
    return [{
        "document_id": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "filename": payload.get("filename"),
        "content": content,
    }]


def handle(payload: Optional[Dict[str, Any]] = None, repo: Any = None) -> Dict[str, Any]:
    data = dict(payload or {})
    content = str(data.get("content") or "")
    question = str(data.get("question") or "").strip()
    filename = str(data.get("filename") or "").strip()

    if content:
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        chunks = retrieval.chunk_text(content)
        record = {
            "filename": filename or ("upload-" + digest[:12]),
            "content_type": data.get("content_type") or "text/plain",
            "content": content,
            "question": question,
            "document_id": digest,
            "chunk_count": len(chunks),
        }
        result: Dict[str, Any] = {
            "ok": True,
            "record": record,
            "document_id": digest,
            "chunks": len(chunks),
            "immutable": True,
        }
        if question:
            hits = retrieval.search(question, [{
                "document_id": digest,
                "filename": record["filename"],
                "chunks": chunks,
            }])
            result["answer"] = llm.answer(question, hits)
        result["price_items"] = _price_items(chunks, digest, record["filename"])
        return result

    if question:
        documents = _documents(repo, data)
        hits = retrieval.search(question, documents)
        answer = llm.answer(question, hits)
        priced = [
            item
            for document in documents
            for item in _price_items(
                list(document.get("chunks") or []),
                document.get("document_id"),
                document.get("filename"),
            )
        ]
        return {
            "ok": True,
            "record": {
                "filename": filename or None,
                "content_type": data.get("content_type") or "text/plain",
                "content": None,
                "question": question,
                "document_id": hits[0]["document_id"] if hits else None,
                "chunk_count": len(documents),
            },
            "answer": answer,
            "price_items": priced,
            "indexed_documents": len(documents),
        }

    return {"ok": True, "record": dict(data), "awaiting_input": True,
            "answer": llm.answer("", []), "indexed_documents": 0}
