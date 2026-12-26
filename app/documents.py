"""Document library: encrypted originals, pdf-block text extraction, per-project passage search (no model needed)."""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from factory_stamped.store_blocks import run

from .clock import now_utc
from .errors import AppError, not_found, unprocessable
from .files import hash_bytes, retrieve_bytes, store_bytes, temp_file
from .store import store

SEED_DIR = Path(__file__).parent / "seed"
AUTHORITY_FILES = [
    "1_TEACHING_CONCRETE_POURS.md",
    "2_ENCODED_DATA_CONCRETE_POURS.md",
    "3_FORMULAS_CONCRETE_POURS.md",
]
DOCUMENT_TYPES = ["manual", "specification", "inspection_test_plan", "procedure", "authority_file", "other"]


def collection_name(customer_id: str, project_id: str) -> str:
    return f"tenant:{customer_id}:project:{project_id}"


def extract_text(filename: str, raw: bytes) -> dict[str, Any]:
    """Plain text directly; PDF, Word and Excel through the pdf block."""
    head = raw[:1024]
    looks_binary = head.startswith(b"%PDF-") or head.startswith(b"PK\x03\x04") or head.startswith(b"\xd0\xcf\x11\xe0")
    if not looks_binary:
        try:
            text = raw.decode("utf-8")
            pages = 1
            pages_without = [1] if not text.strip() else []
            return {"text": text, "pages": pages, "pages_without_text": pages_without, "engine": "plain-text"}
        except UnicodeDecodeError:
            pass
    path = temp_file(raw, Path(filename or "upload.bin").suffix or ".bin")
    try:
        # allow_partial lets a cut PDF yield what text it has, with the cut named in "incomplete";
        # without it the block refuses the file and the cut would be hidden in an error string.
        res = run("pdf", input={"file_path": str(path), "filename": filename or "upload", "allow_partial": True})
    except Exception as exc:
        return {"text": "", "pages": 1, "pages_without_text": [1], "engine": "error", "error": str(exc)}
    finally:
        try:
            path.unlink()
        except OSError:
            pass
    if res.get("status") == "error":
        err = str(res.get("error") or "the document could not be read")
        return {"text": "", "pages": 1, "pages_without_text": [1], "engine": "error", "error": err,
                **({"incomplete": err} if "cut" in err.lower() else {})}
    incomplete = res.get("incomplete")
    return {
        "text": res.get("text") or "", "pages": int(res.get("pages") or 1),
        "pages_without_text": list(res.get("pages_without_text") or []),
        "engine": res.get("engine") or "pdf-block",
        **({"incomplete": incomplete} if incomplete else {}),
    }


def _page_chunks(text: str, pages: int) -> list[tuple[int, str]]:
    if not text.strip():
        return []
    # explicit markers from OCR/other extractors
    parts = re.split(r"(?m)^--- page (\d+) ---\s*$", text)
    if len(parts) > 1:
        out = []
        for i in range(1, len(parts), 2):
            try:
                num = int(parts[i])
            except Exception:
                num = 1
            out.append((num, parts[i + 1] if i + 1 < len(parts) else ""))
        return out
    if "\f" in text:
        return [(i + 1, chunk) for i, chunk in enumerate(text.split("\f")) if chunk.strip()]
    return [(1, text)]


def split_passages(text: str, pages: int) -> list[dict[str, Any]]:
    passages: list[dict[str, Any]] = []
    index = 0
    for page, page_text in _page_chunks(text, pages):
        section = ""
        buffer = ""
        lines = page_text.splitlines()
        for line in lines:
            stripped = line.strip()
            heading = None
            if stripped.startswith("#"):
                heading = stripped.lstrip("#").strip()
            elif re.match(r"^(Formula|Section|Part|Chapter)\s+[0-9A-Z]", stripped) and len(stripped) <= 120:
                heading = stripped
            elif re.match(r"^[0-9]+(\.[0-9]+)+\s+[A-Z]", stripped) and len(stripped) <= 120:
                heading = stripped
            if heading:
                if buffer.strip():
                    passages.append({"page": page, "section": section, "text": buffer.strip(), "passage_index": index})
                    index += 1
                    buffer = ""
                section = heading
                buffer = heading + "\n"
                continue
            if not stripped:
                if buffer.strip() and len(buffer) > 300:
                    passages.append({"page": page, "section": section, "text": buffer.strip(), "passage_index": index})
                    index += 1
                    buffer = ""
                elif buffer and not buffer.endswith("\n\n"):
                    buffer += "\n"
                continue
            if len(buffer) + len(stripped) + 1 > 900 and buffer.strip():
                passages.append({"page": page, "section": section, "text": buffer.strip(), "passage_index": index})
                index += 1
                buffer = ""
            buffer += stripped + "\n"
        if buffer.strip():
            passages.append({"page": page, "section": section, "text": buffer.strip(), "passage_index": index})
            index += 1
    return passages


def _index_passages(customer_id: str, project_id: str, document_id: str, title: str, document_type: str,
                    authority_name: Optional[str], passages: list[dict[str, Any]]) -> int:
    if not passages:
        return 0
    docs = []
    ids = []
    metas = []
    for p in passages:
        vid = "ps_" + uuid.uuid4().hex
        ids.append(vid)
        docs.append({
            "id": vid,
            "text": p["text"],
            "metadata": {"customer_id": customer_id, "project_id": project_id, "document_id": document_id,
                         "title": title, "document_type": document_type, "authority_name": authority_name,
                         "page": p["page"], "section": p["section"], "passage_index": p["passage_index"],
                         "citation": citation_for(title, authority_name, p["page"], p["section"])},
        })
        metas.append(docs[-1]["metadata"])
    try:
        res = run("vector_search", operation="add", input={"collection": collection_name(customer_id, project_id), "documents": docs})
        if res.get("status") == "success":
            stored_ids = res.get("ids") or ids
        else:
            stored_ids = ids
    except Exception:
        stored_ids = ids
    st = store()
    for p, vid in zip(passages, stored_ids):
        st.insert("document_passages", {
            "id": "dp_" + uuid.uuid4().hex, "customer_id": customer_id, "project_id": project_id,
            "document_id": document_id, "page": p["page"], "section": p["section"], "text": p["text"],
            "passage_index": p["passage_index"], "vector_id": vid,
        })
    return len(passages)


def citation_for(title: str, authority_name: Optional[str], page: int, section: str) -> str:
    base = f"document:{authority_name}" if authority_name else (title or "document")
    loc = f"p.{page}"
    if section:
        loc += f" § {section}"
    return f"{base} ({loc})"


def citation_open_url(document_id: str, page: int, section: str = "") -> str:
    """URL that opens the original at the cited page (and carries the section for highlighting)."""
    page = max(1, int(page or 1))
    qs = f"inline=1&page={page}"
    if section:
        qs += f"&section={quote(str(section), safe='')}"
    return f"/api/documents/{document_id}/file?{qs}#page={page}"


def create_document(customer_id: str, project_id: str, title: str, document_type: str, filename: str,
                    raw: bytes, uploaded_by: str, *, is_authority_file: bool = False,
                    authority_name: Optional[str] = None) -> dict[str, Any]:
    if document_type not in DOCUMENT_TYPES:
        raise unprocessable(f"document_type must be one of: {', '.join(DOCUMENT_TYPES)}", "document_type")
    if not isinstance(title, str) or not title.strip():
        raise unprocessable("title is required", "title")
    if not raw:
        raise unprocessable("file must not be empty", "file")
    sha = hash_bytes(raw, filename)
    stored = store_bytes(customer_id, "documents", raw, filename,
                         metadata={"document_id": None, "title": title, "customer_id": customer_id,
                                   "project_id": project_id, "authority_file": bool(is_authority_file)})
    doc_id = "doc_" + uuid.uuid4().hex
    extracted = extract_text(filename, raw)
    pages = int(extracted.get("pages") or 1)
    pages_without = extracted.get("pages_without_text") or []
    passages = split_passages(extracted.get("text") or "", pages)
    incomplete_note = extracted.get("incomplete") or extracted.get("error") if (
        extracted.get("incomplete") or (extracted.get("engine") == "error" and "cut" in str(extracted.get("error") or "").lower())
    ) else None
    if incomplete_note:
        # A cut file must leave a searchable marker rather than vanishing into zero passages.
        passages.append({
            "page": pages or 1, "section": "cut text",
            "text": f"CUT TEXT: {incomplete_note}", "passage_index": len(passages),
        })
    indexed = _index_passages(customer_id, project_id, doc_id, title, document_type, authority_name, passages)
    row = {
        "id": doc_id, "customer_id": customer_id, "project_id": project_id, "title": title.strip(),
        "document_type": document_type, "original_filename": filename or "document",
        "storage_file_id": stored["file_id"], "sha256": sha, "size_bytes": len(raw), "page_count": pages,
        "pages_without_text_json": json.dumps(pages_without), "indexed_passages": indexed,
        "incomplete_note": incomplete_note, "is_authority_file": bool(is_authority_file),
        "authority_name": authority_name, "uploaded_by": uploaded_by, "uploaded_at": now_utc().isoformat(),
    }
    store().insert("documents", row)
    return row


def seed_authority_documents(customer_id: str, project_id: str, uploaded_by: str = "system") -> list[dict[str, Any]]:
    created = []
    for filename in AUTHORITY_FILES:
        existing = store().read("documents", {"customer_id": customer_id, "project_id": project_id,
                                              "authority_name": filename}, limit=1)
        if existing:
            continue
        path = SEED_DIR / filename
        if not path.is_file():
            continue
        raw = path.read_bytes()
        created.append(create_document(
            customer_id, project_id, f"document:{filename}", "authority_file", filename, raw, uploaded_by,
            is_authority_file=True, authority_name=filename,
        ))
    return created


def ensure_authority_seeds_for_existing() -> int:
    count = 0
    try:
        projects = store().read("projects")
    except Exception:
        return 0
    for project in projects:
        try:
            count += len(seed_authority_documents(project["customer_id"], project["id"], project.get("created_by") or "system"))
        except Exception:
            continue
    return count


def document_view(row: dict[str, Any]) -> dict[str, Any]:
    try:
        pages_without = json.loads(row.get("pages_without_text_json") or "[]")
    except Exception:
        pages_without = []
    incomplete = row.get("incomplete_note")
    return {
        "document_id": row["id"], "title": row["title"], "document_type": row["document_type"],
        "page_count": row.get("page_count", 0), "pages_without_text": pages_without,
        "indexed_passages": row.get("indexed_passages", 0), "sha256": row["sha256"],
        "uploaded_at": row.get("uploaded_at"),
        "text_incomplete": bool(incomplete), "incomplete": incomplete,
    }


def list_view(row: dict[str, Any]) -> dict[str, Any]:
    view = document_view(row)
    view.update({
        "project_id": row.get("project_id"), "original_filename": row.get("original_filename"),
        "size_bytes": row.get("size_bytes"), "is_authority_file": bool(row.get("is_authority_file")),
        "authority_name": row.get("authority_name"),
    })
    return view


def search_passages(customer_id: str, project_id: str, query: str, limit: int = 10) -> list[dict[str, Any]]:
    if not isinstance(query, str) or not query.strip():
        raise unprocessable("q is required", "q")
    q = query.strip()
    limit = max(1, min(int(limit or 10), 100))
    results: list[dict[str, Any]] = []
    try:
        res = run("vector_search", operation="search",
                  input={"collection": collection_name(customer_id, project_id), "query": q, "n_results": limit})
        for item in res.get("results") or []:
            score = float(item.get("score") or 0)
            if score <= 0:
                continue
            meta = item.get("metadata") or {}
            results.append({
                "document_id": meta.get("document_id"), "title": meta.get("title"),
                "document_type": meta.get("document_type"), "authority_name": meta.get("authority_name"),
                "page": meta.get("page", 1), "section": meta.get("section") or "",
                "text": item.get("text") or "", "score": round(score, 4),
                "citation": meta.get("citation") or citation_for(meta.get("title") or "", meta.get("authority_name"),
                                                                  int(meta.get("page") or 1), meta.get("section") or ""),
                "open_url": citation_open_url(str(meta.get("document_id") or ""), int(meta.get("page") or 1),
                                              meta.get("section") or ""),
            })
    except Exception:
        results = []
    if not results:
        # Works with no model and even if the vector index is unavailable: content search over stored passages.
        rows = store().read("document_passages", {"customer_id": customer_id, "project_id": project_id})
        words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if len(w) > 1]
        docs = {d["id"]: d for d in store().read("documents", {"customer_id": customer_id, "project_id": project_id})}
        scored = []
        for row in rows:
            text_l = (row.get("text") or "").lower()
            score = sum(text_l.count(w) for w in words)
            if score:
                doc = docs.get(row["document_id"]) or {}
                scored.append((score, row, doc))
        scored.sort(key=lambda x: -x[0])
        for score, row, doc in scored[:limit]:
            results.append({
                "document_id": row["document_id"], "title": doc.get("title"),
                "document_type": doc.get("document_type"), "authority_name": doc.get("authority_name"),
                "page": row.get("page", 1), "section": row.get("section") or "",
                "text": row.get("text") or "", "score": float(score),
                "citation": citation_for(doc.get("title") or "", doc.get("authority_name"),
                                         int(row.get("page") or 1), row.get("section") or ""),
                "open_url": citation_open_url(str(row["document_id"]), int(row.get("page") or 1),
                                              row.get("section") or ""),
            })
    return results[:limit]
