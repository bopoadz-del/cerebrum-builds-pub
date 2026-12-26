"""Record export routes: pour, striking assessment, inspection request, non-conformance, diary and test register."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import audit, exports, rbac
from ..auth import get_identity, read_json
from ..errors import require_fields, require_fixed
from ..store import store

router = APIRouter()


async def _format(request: Request) -> str:
    data = await read_json(request)
    require_fields(data, ["format"])
    require_fixed(data, "format", exports.FORMATS)
    return data["format"]


@router.post("/api/pours/{pour_id}/export")
async def export_pour(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    title, content, sections = exports.build_pour_document(identity.customer_id, pour)
    result = exports.write_document(title, content, fmt, f"pour-{pour.get('element_name') or pour_id}")
    audit.log(identity, "export.pour", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}


@router.post("/api/pours/{pour_id}/exports/striking-assessment")
async def export_striking(pour_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    pour = store().require_one("pours", pour_id, identity.customer_id, "pour")
    rbac.require_project_access(identity, pour["project_id"])
    title, content, sections = exports.build_striking_document(identity.customer_id, pour)
    result = exports.write_document(title, content, fmt, f"striking-assessment-{pour.get('element_name') or pour_id}")
    audit.log(identity, "export.striking", resource_type="pour", resource_id=pour_id, project_id=pour["project_id"],
              category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}


@router.post("/api/inspection-requests/{ir_id}/export")
async def export_inspection(ir_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    ir = store().require_one("inspection_requests", ir_id, identity.customer_id, "inspection request")
    rbac.require_project_access(identity, ir["project_id"])
    title, content, sections = exports.build_inspection_document(identity.customer_id, ir)
    result = exports.write_document(title, content, fmt, f"inspection-{ir.get('ir_number') or ir_id}")
    audit.log(identity, "export.inspection", resource_type="inspection_request", resource_id=ir_id,
              project_id=ir["project_id"], category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}


@router.post("/api/nonconformances/{ncr_id}/export")
async def export_ncr(ncr_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    ncr = store().require_one("nonconformances", ncr_id, identity.customer_id, "non-conformance")
    rbac.require_project_access(identity, ncr["project_id"])
    title, content, sections = exports.build_ncr_document(identity.customer_id, ncr)
    result = exports.write_document(title, content, fmt, f"ncr-{ncr.get('ncr_number') or ncr_id}")
    audit.log(identity, "export.nonconformance", resource_type="nonconformance", resource_id=ncr_id,
              project_id=ncr["project_id"], category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}


@router.post("/api/diaries/{diary_id}/export")
async def export_diary(diary_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    diary = store().require_one("diaries", diary_id, identity.customer_id, "diary")
    rbac.require_project_access(identity, diary["project_id"])
    title, content, sections = exports.build_diary_document(identity.customer_id, diary)
    result = exports.write_document(title, content, fmt, f"diary-{diary.get('site_name')}-{diary.get('diary_date')}")
    audit.log(identity, "export.diary", resource_type="diary", resource_id=diary_id, project_id=diary["project_id"],
              category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}


@router.post("/api/projects/{project_id}/exports/cylinder-tests")
async def export_cylinder_register(project_id: str, request: Request) -> dict[str, Any]:
    identity = get_identity(request)
    fmt = await _format(request)
    project = rbac.require_project(identity, project_id)
    rbac.require_project_access(identity, project_id)
    title, content, sections = exports.build_cylinder_register_document(identity.customer_id, project)
    result = exports.write_document(title, content, fmt, f"cylinder-test-register-{project.get('name') or project_id}")
    audit.log(identity, "export.cylinder_register", resource_type="project", resource_id=project_id,
              project_id=project_id, category="export", details={"format": fmt, "sha256": result["sha256"]})
    return {**result, "included_sections": sections}
