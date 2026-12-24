"""vector_search adapter: semantic-style retrieval over Handy's own records.

Keeps an in-memory index of job, bid, hold, ledger and certificate text rebuilt
from the product store; search returns the record ids and scores that the
in-product answers cite.  No external service or model is called.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


class Collection:
    """In-memory document collection shaped like the vector_search block."""

    def __init__(self):
        self.docs: list[dict] = []

    def add(self, doc_id: str, text: str, kind: str = "record", meta: dict | None = None) -> dict:
        entry = {"id": doc_id, "text": text or "", "kind": kind, "meta": meta or {},
                 "_tokens": _tokens(text)}
        self.docs = [d for d in self.docs if d["id"] != doc_id]
        self.docs.append(entry)
        return {"id": doc_id, "kind": kind}

    def count(self) -> int:
        return len(self.docs)

    def list(self) -> list[dict]:
        return [{"id": d["id"], "kind": d["kind"], "meta": d["meta"]} for d in self.docs]

    def delete(self, doc_id: str) -> bool:
        before = len(self.docs)
        self.docs = [d for d in self.docs if d["id"] != doc_id]
        return len(self.docs) != before

    def search(self, query: str, k: int = 8) -> list[dict]:
        q_tokens = _tokens(query)
        if not q_tokens:
            return []
        scored = []
        for doc in self.docs:
            overlap = len(q_tokens & doc["_tokens"])
            exact = 0
            lowered = doc["text"].lower()
            for token in q_tokens:
                if len(token) >= 3 and token in lowered:
                    exact += 1
            score = overlap + 0.5 * exact
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [
            {"id": doc["id"], "kind": doc["kind"], "score": round(score, 3),
             "text": doc["text"], "meta": doc["meta"]}
            for score, doc in scored[:k]
        ]


def build_documents(conn) -> list[dict]:
    """Rebuild the index content from the product store."""
    docs = []
    for row in conn.execute("SELECT * FROM jobs").fetchall():
        text = " ".join(str(row[k] or "") for k in (
            "job_id", "trade_category", "description", "location_text", "status", "preferred_date",
            "budget_aed", "currency", "agreed_price_aed", "fee_aed", "vat_aed", "contractor_net_aed"))
        docs.append({"id": row["job_id"], "kind": "job", "text": text,
                     "meta": {"job_id": row["job_id"], "status": row["status"],
                              "trade_category": row["trade_category"]}})
    for row in conn.execute("SELECT * FROM bids").fetchall():
        text = f"{row['bid_id']} bid {row['job_id']} contractor {row['contractor_profile_id']} " \
               f"amount {row['amount_aed']} {row['currency']} duration {row['duration_days']} days " \
               f"status {row['status']} {row['note'] or ''}"
        docs.append({"id": row["bid_id"], "kind": "bid", "text": text,
                     "meta": {"bid_id": row["bid_id"], "job_id": row["job_id"], "status": row["status"]}})
    for row in conn.execute("SELECT * FROM holds").fetchall():
        text = f"{row['hold_id']} payment hold job {row['job_id']} agreed {row['agreed_price_aed']} " \
               f"fee {row['fee_aed']} vat {row['vat_aed']} net {row['contractor_net_aed']} " \
               f"total {row['hold_total_aed']} {row['currency']}"
        docs.append({"id": row["hold_id"], "kind": "hold", "text": text,
                     "meta": {"hold_id": row["hold_id"], "job_id": row["job_id"]}})
    for row in conn.execute("SELECT * FROM ledger").fetchall():
        text = f"{row['entry_id']} ledger {row['entry_type']} job {row['job_id']} " \
               f"amount {row['amount_aed']} {row['currency']} {row['note'] or ''}"
        docs.append({"id": row["entry_id"], "kind": "ledger", "text": text,
                     "meta": {"entry_id": row["entry_id"], "job_id": row["job_id"],
                              "entry_type": row["entry_type"]}})
    for row in conn.execute("SELECT * FROM certificates").fetchall():
        text = f"{row['certificate_id']} certificate {row['trade_category']} {row['certificate_type']} " \
               f"number {row['certificate_number']} status {row['status']} expires {row['expires_on']} " \
               f"contractor {row['contractor_profile_id']}"
        docs.append({"id": row["certificate_id"], "kind": "certificate", "text": text,
                     "meta": {"certificate_id": row["certificate_id"],
                              "trade_category": row["trade_category"],
                              "certificate_type": row["certificate_type"],
                              "status": row["status"]}})
    for row in conn.execute("SELECT * FROM invoices").fetchall():
        text = f"{row['invoice_id']} invoice job {row['job_id']} version {row['version']} " \
               f"kind {row['kind']} status {row['status']} agreed {row['agreed_price_aed']} " \
               f"fee {row['fee_aed']} vat {row['vat_aed']} net {row['contractor_net_aed']}"
        docs.append({"id": row["invoice_id"], "kind": "invoice", "text": text,
                     "meta": {"invoice_id": row["invoice_id"], "job_id": row["job_id"],
                              "status": row["status"]}})
    return docs


def build_collection(conn, keep_ids: set[str] | None = None) -> Collection:
    col = Collection()
    for doc in build_documents(conn):
        if keep_ids is not None and doc["id"] not in keep_ids:
            continue
        col.add(doc["id"], doc["text"], doc["kind"], doc["meta"])
    return col


def search(documents: list[dict], query: str, k: int = 8) -> list[dict]:
    col = Collection()
    for doc in documents:
        col.add(doc["id"], doc["text"], doc["kind"], doc.get("meta"))
    return col.search(query, k=k)


def run(operation: str, **kwargs):
    if operation == "add":
        return {"added": {"id": kwargs.get("id")}}
    if operation == "search":
        return {"results": search(kwargs.get("documents") or [], kwargs.get("query", ""),
                                  kwargs.get("k", 8))}
    if operation == "list":
        return {"results": [d["id"] for d in kwargs.get("documents") or []]}
    if operation == "count":
        return {"count": len(kwargs.get("documents") or [])}
    if operation == "create_collection":
        return {"created": True}
    if operation == "list_collections":
        return {"collections": ["handy_records"]}
    if operation == "delete_collection":
        return {"deleted": True}
    raise ValueError(f"unknown vector_search operation: {operation}")
