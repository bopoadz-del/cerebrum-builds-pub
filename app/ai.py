"""Adapter to the kernel_harness block: one assistant folder per customer, authority files and formulas as data.

The model does the reasoning; the product serves it, cites sources, removes unsupported figures,
records each turn in its own table, and answers clearly when no AI model is connected.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

from factory_stamped.store_blocks import load

from .clock import now_utc
from .config import get_settings
from .errors import AppError, not_found, unprocessable
from .store import store

_mod = load("kernel_harness")
Assistant = _mod.Assistant
KEEPER = getattr(_mod, "KEEPER", "assistant-keeper")
_start_company = getattr(_mod, "start_company", None)

_lock = threading.Lock()

AI_KEY_ENVS = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"]


def _key_envs_set() -> list[str]:
    return [name for name in AI_KEY_ENVS if (os.getenv(name) or "").strip()]


def ai_connected_flag() -> bool:
    return bool(_key_envs_set())


def _company_name(customer_id: str) -> str:
    rows = store().read("projects", {"customer_id": customer_id}, limit=1)
    return (rows[0]["name"] if rows else "Concrete Pour Platform") or "Concrete Pour Platform"


def _folder(customer_id: str) -> Path:
    return get_settings().assistant_root / str(customer_id)


def _apply_env_overrides(folder: Path) -> None:
    """OPENAI_BASE_URL and AI_MODEL are deploy settings applied to the customer's harness config."""
    s = get_settings()
    if not (s.openai_base_url or s.ai_model):
        return
    path = folder / "harness.json"
    if not path.is_file():
        return
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    changed = False
    if s.openai_base_url:
        for p in cfg.get("providers", []):
            if p.get("name") == "openai":
                p["base_url"] = s.openai_base_url
                changed = True
    if s.ai_model:
        for m in cfg.get("models", []):
            if m.get("provider") == "openai":
                m["model"] = s.ai_model
                changed = True
    if changed:
        try:
            path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass


def get_assistant(customer_id: str) -> Any:
    folder = _folder(customer_id)
    with _lock:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / "harness.json").is_file() and _start_company is not None:
                _start_company(folder, _company_name(customer_id), admin=KEEPER)
            _apply_env_overrides(folder)
            return Assistant(folder, _company_name(customer_id))
        except Exception as exc:
            raise AppError(503, f"the assistant folder could not be opened: {type(exc).__name__}: {exc}") from exc


def formula_catalogue_text() -> bytes:
    catalogue = {
        "source": "document:3_FORMULAS_CONCRETE_POURS.md",
        "formulas": [
            {"key": "formula_1", "name": "concrete volume", "unit": "m3",
             "inputs": ["shape", "length_m", "width_m", "thickness_m", "diameter_m", "height_m", "element_count", "waste_percent"],
             "notes": "missing dimension asked by name; waste never assumed; waste 0<w<1 refused; round 3 decimals"},
            {"key": "formula_2", "name": "volume poured against planned", "unit": "m3 / %",
             "inputs": ["net_planned_volume_m3", "volume_poured_m3"],
             "notes": "negative difference means more poured than planned; below 10% minor, 10% or more major; refused while pour not finished"},
            {"key": "formula_3", "name": "early strength from temperatures", "unit": "N/mm2",
             "inputs": ["temperatures_c", "duration_hours", "grade", "maturity_datum_c", "maturity_reference_c", "maturity_a_days", "maturity_b"],
             "notes": "datum -10, reference 20, a 4.0 days, b 0.85; share never above 1; formwork support only, not acceptance; no temperatures -> refuse"},
            {"key": "formula_4", "name": "when wall formwork may be struck", "unit": "hours",
             "inputs": ["proposed_hours", "project_min_hours", "strength_source", "strength_at_striking_nmm2", "designer_required_nmm2"],
             "notes": "floor 12 h or 8 h only with referenced Engineer approval; H largest of floor, proposed, project time; strength never lowers H; no fc or fd -> strength not proven"},
            {"key": "formula_5", "name": "strength of one cylinder", "unit": "N/mm2",
             "inputs": ["failure_load_kn", "diameter_mm"],
             "notes": "diameter default 150 mm; accepted 100-300 mm; cylinder only; no cube or core conversion"},
            {"key": "formula_6", "name": "28-day acceptance", "unit": "N/mm2",
             "inputs": ["grade", "tests"],
             "notes": "average of any three tests in a row >= fck; single test >= fck-3.5 when fck<=35 else >=0.90*fck; fewer than three -> not enough tests yet; exact comparisons"},
            {"key": "formula_7", "name": "mass concrete temperature check", "unit": "degC",
             "inputs": ["core_temperature_c", "surface_temperature_c"],
             "notes": "risk when core > 70 or core-surface difference > 20; exactly 20.0 passes"},
            {"key": "formula_8", "name": "curing time to reach a share of the strength", "unit": "days",
             "inputs": ["target_share", "a_days", "b"],
             "notes": "0<R<=1; refuse when 1-bR<=0; defaults a 4.0, b 0.85; if temperatures recorded use formula 3"},
        ],
        "limits_source": "document:2_ENCODED_DATA_CONCRETE_POURS.md",
        "decisions": "The project's own specification comes first when stricter; missing is shown as missing, never zero; name every default used; history stays.",
    }
    return json.dumps(catalogue, indent=2).encode("utf-8")


def _groups_for(customer_id: str, user_id: str) -> list[str]:
    groups = {"all"}
    rows = store().read("project_roles", {"customer_id": customer_id, "user_id": user_id})
    for row in rows:
        groups.add(f"project_{row['project_id']}")
        groups.add(f"role_{row['project_role']}")
    return sorted(groups)


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._: -]", "_", name or "file").strip() or "file"
    return cleaned[:180]


def _ensure_file(assistant: Any, uploader_id: str, uploader_groups: list[str], name: str, raw: bytes,
                 share_with: list[str]) -> None:
    try:
        known = set(assistant.files(uploader_id))
        if any(Path(p).name == name for p in known):
            return
    except Exception:
        pass
    try:
        assistant.add_file(uploader_id, name, raw, share_with=share_with, data_class="internal")
    except Exception:
        # A shared group may not be known to the uploader yet; ensure their groups include the share list.
        pass


def ensure_assistant_ready(customer_id: str, project_id: str, asker_id: str) -> Any:
    assistant = get_assistant(customer_id)
    asker_groups = sorted(set(_groups_for(customer_id, asker_id)) | {f"project_{project_id}"})
    try:
        assistant.person(asker_id, groups=asker_groups)
    except Exception:
        pass
    # Pick a project creator or first admin as the data uploader and register all project role holders as people.
    project = store().get("projects", project_id) or {}
    uploader_id = project.get("created_by") or asker_id
    uploader_groups = sorted(set(_groups_for(customer_id, uploader_id)) | {"all", f"project_{project_id}"})
    try:
        assistant.person(uploader_id, groups=uploader_groups)
    except Exception:
        pass
    for role_row in store().read("project_roles", {"customer_id": customer_id, "project_id": project_id}):
        uid = role_row["user_id"]
        try:
            assistant.person(uid, groups=_groups_for(customer_id, uid))
        except Exception:
            continue
    # Authority files and the checked formula catalogue are available to everyone in the customer.
    from .documents import SEED_DIR, AUTHORITY_FILES
    for filename in AUTHORITY_FILES:
        p = SEED_DIR / filename
        if p.is_file():
            _ensure_file(assistant, uploader_id, uploader_groups, filename, p.read_bytes(), ["all"])
    _ensure_file(assistant, uploader_id, uploader_groups, "checked_formula_catalogue.json",
                 formula_catalogue_text(), ["all"])
    # Customer documents for this project.
    docs = store().read("documents", {"customer_id": customer_id, "project_id": project_id})
    from .files import retrieve_bytes
    for doc in docs:
        try:
            if doc.get("is_authority_file"):
                continue
            raw = retrieve_bytes(customer_id, "documents", doc["storage_file_id"])
            name = _safe_name(f"{doc['id']}_{doc.get('original_filename') or 'document'}")
            _ensure_file(assistant, uploader_id, uploader_groups, name, raw, [f"project_{project_id}"])
        except Exception:
            continue
    return assistant


def _enrich_sources(customer_id: str, project_id: str, sources: Any) -> list[Any]:
    """Give every assistant source its product document id, page, section and a citation open URL."""
    from . import documents
    from .files import retrieve_bytes
    try:
        docs = store().read("documents", {"customer_id": customer_id, "project_id": project_id})
    except Exception:
        docs = []
    by_id = {d["id"]: d for d in docs}
    by_authority = {d.get("authority_name"): d for d in docs if d.get("authority_name")}
    enriched: list[Any] = []
    for item in sources or []:
        if not isinstance(item, dict):
            enriched.append(item)
            continue
        src = dict(item)
        if src.get("kind") == "file":
            path = str(src.get("path") or "")
            base = Path(path).name if path else ""
            pointer = str(src.get("pointer") or "")
            token = pointer.split("@", 1)[0] if "@" in pointer else base
            doc = by_authority.get(base) or by_id.get(token)
            if doc is None:
                m = re.match(r"^(doc_[0-9a-f]+)_", base)
                if m:
                    doc = by_id.get(m.group(1))
            if doc is None and base:
                for d in docs:
                    if d["id"] in base or d["id"] in pointer:
                        doc = d
                        break
            page = 1
            mp = re.search(r":page(\d+):", pointer) or re.search(r"(?:#|page[=:])(\d+)", pointer)
            if mp:
                try:
                    page = max(1, int(mp.group(1)))
                except Exception:
                    page = 1
            section = str(src.get("section") or "")
            if doc is not None:
                # xlsx pointers name the sheet; markdown pointers carry text offsets we can match to a passage.
                mt = re.search(r":table:([^:#]+)", pointer)
                if mt:
                    section = mt.group(1)
                else:
                    rows = [r for r in store().read("document_passages", {"customer_id": customer_id,
                                                                           "document_id": doc["id"]})]
                    page_rows = [r for r in rows if int(r.get("page") or 1) == page]
                    off = re.search(r":p:(\d+)-(\d+)", pointer)
                    if off:
                        try:
                            raw = retrieve_bytes(customer_id, "documents", doc["storage_file_id"]).decode(
                                "utf-8", "ignore")
                            snippet = raw[int(off.group(1)):int(off.group(2))].strip()
                            snippet = re.sub(r"^#+\s*", "", snippet).strip()
                            if snippet:
                                for r in rows:
                                    if snippet[:40] and snippet[:40] in (r.get("text") or ""):
                                        section = r.get("section") or ""
                                        page = int(r.get("page") or page)
                                        break
                        except Exception:
                            pass
                    if not section:
                        distinct = sorted({r.get("section") for r in page_rows if r.get("section")})
                        if len(distinct) == 1:
                            section = distinct[0]
                src["document_id"] = doc["id"]
                src["document_title"] = doc.get("title")
                src["document_type"] = doc.get("document_type")
                src["authority_name"] = doc.get("authority_name")
                src["page"] = page
                src["section"] = section
                src["citation"] = documents.citation_for(doc.get("title") or "", doc.get("authority_name"), page, section)
                src["open_url"] = documents.citation_open_url(doc["id"], page, section)
            elif base:
                src["filename"] = base
        enriched.append(src)
    return enriched


def ask(customer_id: str, project_id: str, user_id: str, user_name: str, question: str) -> dict[str, Any]:
    if not isinstance(question, str) or not question.strip():
        raise unprocessable("question is required", "question")
    assistant = ensure_assistant_ready(customer_id, project_id, user_id)
    try:
        res = assistant.ask(user_id, question.strip())
    except Exception as exc:
        return {"answer": "", "sources": [], "removed": [], "ai_connected": ai_connected_flag(),
                "status": "refused", "reason": f"{type(exc).__name__}: {exc}"}
    status = res.get("status")
    if status == "ok":
        return {"answer": res.get("answer") or "",
                "sources": _enrich_sources(customer_id, project_id, res.get("sources") or []),
                "removed": res.get("removed") or [], "ai_connected": True, "status": "ok", "reason": None}
    if status == "unavailable":
        reason = res.get("reason") or "no AI model is connected"
        return {"answer": "No AI model is connected. No question was sent to a model.",
                "sources": [], "removed": [], "ai_connected": False, "status": "unavailable", "reason": reason}
    return {"answer": "", "sources": [], "removed": [], "ai_connected": ai_connected_flag(),
            "status": status or "refused", "reason": res.get("reason")}


def record_turn(customer_id: str, project_id: str, user_id: str, question: str, outcome: dict[str, Any],
                idempotency_key: Optional[str] = None) -> dict[str, Any]:
    from .state import idempotent_get, idempotent_put
    st = store()
    tid = "turn_" + uuid.uuid4().hex
    now = now_utc().isoformat()
    row = {
        "id": tid, "customer_id": customer_id, "project_id": project_id, "user_id": user_id,
        "question": question, "answer": outcome.get("answer") or "",
        "sources_json": json.dumps(outcome.get("sources") or []), "removed_json": json.dumps(outcome.get("removed") or []),
        "ai_connected": bool(outcome.get("ai_connected")), "status": outcome.get("status") or "ok",
        "reason": outcome.get("reason"), "created_at": now,
    }
    with st.transaction() as t:
        t.insert("assistant_turns", row)
        if idempotency_key:
            idempotent_put(t, customer_id, "assistant.question", idempotency_key, {**outcome, "turn_id": tid, "_turn": row})
    return {**outcome, "turn_id": tid, "_turn": row}


def existing_turn(customer_id: str, idempotency_key: str) -> Optional[dict[str, Any]]:
    from .state import idempotent_get
    found = idempotent_get(store(), customer_id, "assistant.question", idempotency_key)
    if found and "turn_id" in found:
        return found
    return None


def turn_view(row: dict[str, Any]) -> dict[str, Any]:
    try:
        sources = json.loads(row.get("sources_json") or "[]")
    except Exception:
        sources = []
    try:
        removed = json.loads(row.get("removed_json") or "[]")
    except Exception:
        removed = []
    return {
        "turn_id": row["id"], "question": row.get("question"), "answer": row.get("answer"),
        "sources": sources, "removed": removed, "ai_connected": bool(row.get("ai_connected")),
        "status": row.get("status"), "reason": row.get("reason"), "created_at": row.get("created_at"),
    }


def status_for_admin(customer_id: str) -> dict[str, Any]:
    connected = False
    provider = None
    model = None
    status = "no AI model connected"
    try:
        assistant = get_assistant(customer_id)
        is_ready, why = assistant.connected()
        connected = bool(is_ready)
        if is_ready:
            status = f"connected: {why}"
            # discover first provider/model from config
            try:
                cfg_path = _folder(customer_id) / "harness.json"
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                keys_by_provider = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
                                    "gemini": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}
                ready_providers = [p["name"] for p in cfg.get("providers", [])
                                   if os.getenv(p.get("api_key_env") or keys_by_provider.get(p.get("name"), ""), "").strip()]
                provider = ready_providers[0] if ready_providers else None
                for m in cfg.get("models", []):
                    if m.get("provider") == provider:
                        model = m.get("model")
                        break
                if provider == "openai" and get_settings().ai_model:
                    model = get_settings().ai_model
            except Exception:
                pass
        else:
            status = f"no AI model connected: {why}"
    except Exception as exc:
        status = f"no AI model connected: {type(exc).__name__}"
    return {"ai_connected": connected, "provider": provider, "model": model, "status": status}


def probe_admin(customer_id: str, user_id: str, probe: str) -> dict[str, Any]:
    if not isinstance(probe, str) or not probe.strip():
        raise unprocessable("probe is required", "probe")
    try:
        assistant = get_assistant(customer_id)
        groups = _groups_for(customer_id, user_id) or ["all"]
        assistant.person(user_id, groups=groups)
        res = assistant.ask(user_id, probe.strip())
    except Exception as exc:
        return {"connected": False, "status": "unavailable", "message": f"{type(exc).__name__}: {exc}"}
    if res.get("status") == "ok":
        return {"connected": True, "status": "ok", "message": res.get("answer") or ""}
    if res.get("status") == "unavailable":
        return {"connected": False, "status": "unavailable", "message": res.get("reason") or "no AI model is connected"}
    return {"connected": False, "status": res.get("status") or "refused", "message": res.get("reason") or "the model refused"}
