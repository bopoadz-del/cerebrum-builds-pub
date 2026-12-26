"""Project routes: create, list, read, project specification overrides and exceedance authority."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request

from .. import audit, rbac
from ..auth import get_identity, read_json
from ..calculations import limits
from ..calculations.exact import num
from ..clock import now_iso, today_iso
from ..errors import not_found, require_fields, require_fixed, unprocessable
from ..state import run_write
from ..store import store

router = APIRouter()


def _project_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "project_id": row["id"], "name": row.get("name"), "site_name": row.get("site_name"),
        "timezone": row.get("timezone"), "spec_reference": row.get("spec_reference"),
        "created_at": row.get("created_at"), "authorised_exceedance_role": row.get("authorised_exceedance_role"),
        "authorised_exceedance_role_source": row.get("authorised_exceedance_role_source"),
    }


@router.post("/api/projects")
async def create_project(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    data = await read_json(request)
    require_fields(data, ["name", "site_name", "timezone"])
    result = rbac.create_project(identity, data["name"], data["site_name"], data["timezone"],
                                 data.get("spec_reference"), data.get("idempotency_key"))
    audit.log(identity, "project.created", resource_type="project", resource_id=result["project_id"],
              project_id=result["project_id"], category="project", details={"name": data["name"]})
    return result


@router.get("/api/projects")
async def list_projects(request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    if not identity.customer_id:
        return {"projects": [], "count": 0}
    rows = store().read("projects", {"customer_id": identity.customer_id}, order="created_at")
    return {"projects": [_project_summary(r) for r in rows], "count": len(rows)}


@router.get("/api/projects/{project_id}")
async def read_project(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    row = rbac.require_project(identity, project_id)
    overrides = store().count("project_settings", {"customer_id": identity.customer_id, "project_id": project_id})
    return {
        "project_id": row["id"], "name": row.get("name"), "site_name": row.get("site_name"),
        "timezone": row.get("timezone"), "spec_reference": row.get("spec_reference"),
        "created_at": row.get("created_at"), "formula_settings_count": overrides,
        "authorised_exceedance_role": row.get("authorised_exceedance_role"),
        "authorised_exceedance_role_source": row.get("authorised_exceedance_role_source"),
    }


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return num(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


@router.get("/api/projects/{project_id}/settings")
async def get_project_settings(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project_access(identity, project_id)
    st = store()
    rows = st.read("project_settings", {"customer_id": identity.customer_id, "project_id": project_id},
                   order=["key", "version"])
    overrides = [{
        "override_id": r["id"], "key": r["key"], "value": num(limits.decimal(r["value"], r["key"])),
        "source": r["source"], "version": r.get("version"), "effective_from": r.get("effective_from"),
        "changed_by": r.get("changed_by"), "created_at": r.get("created_at"),
    } for r in rows]
    resolved = limits.resolve_settings(identity.customer_id, project_id)
    effective = {}
    for key, item in resolved.items():
        effective[key] = _plain({
            "key": key, "value": item["value"], "source": item["source"], "from": item["from"],
            "version": item.get("version"), "effective_from": item.get("effective_from"),
            "general": item.get("general"), "project_override": item.get("project_override"),
        })
    return {"overrides": overrides, "effective_settings": effective}


@router.put("/api/projects/{project_id}/settings")
async def put_project_settings(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    project = rbac.require_project(identity, project_id)
    rbac.require_project_role(identity, project_id, ["admin"])
    data = await read_json(request)
    require_fields(data, ["key", "value", "source"])
    key, value, source = limits.validate_setting(data.get("key"), data.get("value"), data.get("source"))
    customer_id = identity.customer_id
    effective_from = today_iso(project.get("timezone"))
    general = limits.resolve_settings(customer_id, None)["key" if False else key] if False else limits.resolve_settings(customer_id, None)[key]
    direction = limits.DEFAULTS[key]["stricter"]
    gv = general["value"]
    applicable = (value > gv) if direction == "max" else (value < gv)

    def _do(t: Any) -> dict[str, Any]:
        existing = t.read("project_settings", {"customer_id": customer_id, "project_id": project_id, "key": key})
        version = max([int(r.get("version") or 0) for r in existing] + [0]) + 1
        oid = "pset_" + uuid.uuid4().hex
        t.insert("project_settings", {
            "id": oid, "customer_id": customer_id, "project_id": project_id, "key": key, "value": str(value),
            "source": source, "version": version, "effective_from": effective_from,
            "changed_by": identity.user_id, "created_at": now_iso(),
        })
        return {"override_id": oid, "project_id": project_id, "key": key, "value": num(value), "source": source,
                "applies_stricter": bool(applicable)}
    result = run_write(customer_id, f"project.settings:{project_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "project.setting_changed", resource_type="project_setting", resource_id=result["override_id"],
              project_id=project_id, category="admin",
              details={"key": key, "value": str(value), "source": source, "applies_stricter": result["applies_stricter"]})
    return result


@router.post("/api/projects/{project_id}/exceedance-authority")
async def set_exceedance_authority(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    rbac.require_project(identity, project_id)
    rbac.require_project_role(identity, project_id, ["admin"])
    data = await read_json(request)
    require_fields(data, ["authorised_role", "source_document"])
    require_fixed(data, "authorised_role", rbac.PROJECT_ROLES)
    source = data["source_document"]
    if not isinstance(source, str) or not source.strip() or source.strip().lower() in ("unknown", "not given", "none", "n/a"):
        raise unprocessable("source_document must name the document clause; when documents name nobody the project keeps none", "source_document")
    customer_id = identity.customer_id

    def _do(t: Any) -> dict[str, Any]:
        t.update("projects", {"authorised_exceedance_role": data["authorised_role"],
                              "authorised_exceedance_role_source": source.strip(),
                              "authorised_exceedance_role_set_by": identity.user_id}, {"id": project_id})
        return {"project_id": project_id, "authorised_role": data["authorised_role"],
                "source_document": source.strip(), "set_by": identity.user_id}
    result = run_write(customer_id, f"project.exceedance_authority:{project_id}", data.get("idempotency_key"), _do)
    audit.log(identity, "project.exceedance_authority_set", resource_type="project", resource_id=project_id,
              project_id=project_id, category="admin",
              details={"authorised_role": result["authorised_role"], "source_document": result["source_document"]})
    return result
