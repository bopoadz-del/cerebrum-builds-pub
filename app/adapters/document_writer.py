"""The document_writer block: PDF and Excel reports from one document form."""

from __future__ import annotations

from typing import Any

from factory_stamped.store_blocks import run


def write(title: str, content: list[dict[str, Any]], fmt: str, file_name: str) -> dict[str, Any]:
    try:
        result = run("document_writer", input={
            "title": title,
            "content": content,
            "format": fmt,
            "file_name": file_name,
        })
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(result, dict) or not result.get("files"):
        return {"ok": False, "error": (result or {}).get("error", "document_writer returned no file")}
    file_info = result["files"][0]
    return {"ok": True, "file": file_info, "notes": result.get("notes") or []}
