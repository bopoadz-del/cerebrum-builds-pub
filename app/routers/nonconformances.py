"""Non-conformance routes: raise (direct or from records), read, photograph evidence, decisions and corrections."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Response, UploadFile
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import nonconformances_service

router = APIRouter(prefix="/api", tags=["non-conformances"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Kind = Literal["inspection", "strength", "workmanship", "other"]
NcrField = Literal["requirement", "corrective_action", "kind"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RaiseBody(_Model):
    requirement: RequiredText
    kind: Kind


class CloseOutBody(_Model):
    corrective_action: RequiredText


class ReasonBody(_Model):
    reason: RequiredText


class CorrectionBody(_Model):
    field: NcrField
    new_value: RequiredText
    reason: RequiredText


@router.post("/pours/{pour_id}/non-conformances")
def raise_nonconformance(pour_id: str, body: RaiseBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.raise_nonconformance(principal, pour_id, body.requirement, body.kind)


@router.get("/pours/{pour_id}/non-conformances")
def list_ncrs(pour_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.list_ncrs(principal, pour_id)


@router.post("/inspections/{inspection_id}/non-conformances")
def raise_from_inspection(
    inspection_id: str,
    body: RaiseBody,
    principal: Principal = Depends(get_principal),
) -> dict:
    return nonconformances_service.raise_from_inspection(
        principal,
        inspection_id,
        body.requirement,
        body.kind,
    )


@router.post("/cylinder-breaks/{break_id}/non-conformances")
def raise_from_break(break_id: str, body: RaiseBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.raise_from_break(
        principal,
        break_id,
        body.requirement,
        body.kind,
    )


@router.get("/non-conformances/{ncr_id}")
def get_ncr(ncr_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.get_ncr(principal, ncr_id)


@router.post("/non-conformances/{ncr_id}/photo")
async def upload_photo(
    ncr_id: str,
    photo: UploadFile = File(...),
    principal: Principal = Depends(get_principal),
) -> dict:
    content = await photo.read()
    return nonconformances_service.upload_photo(
        principal,
        ncr_id,
        content,
        photo.filename or "upload",
        photo.content_type,
    )


@router.get("/non-conformances/{ncr_id}/photo")
def get_photo(ncr_id: str, principal: Principal = Depends(get_principal)) -> Response:
    found = nonconformances_service.get_photo(principal, ncr_id)
    headers = {
        "Content-Disposition": f'inline; filename="{found["filename"].replace(chr(34), "")}"',
        "X-Filename": str(found["filename"]),
        "X-Content-Type": str(found["content_type"]),
        "X-Hash": str(found["hash"] or ""),
        "X-Uploaded-At": str(found["uploaded_at"] or ""),
        "X-Hash-Seen-Before": "true" if found["hash_seen_before"] else "false",
        "X-Hash-Other-Ncr-Ids": json.dumps(found["hash_other_ncr_ids"]),
        "X-Photo-Filename": str(found["filename"]),
        "X-Photo-Content-Type": str(found["content_type"]),
        "X-Photo-Hash": str(found["hash"] or ""),
        "X-Photo-Uploaded-At": str(found["uploaded_at"] or ""),
    }
    return Response(content=found["content"], media_type=found["content_type"], headers=headers)


@router.post("/non-conformances/{ncr_id}/close-out")
def close_out(ncr_id: str, body: CloseOutBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.close_out(principal, ncr_id, body.corrective_action)


@router.post("/non-conformances/{ncr_id}/close-out/take-back")
def take_back_close_out(ncr_id: str, body: ReasonBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.take_back_close_out(principal, ncr_id, body.reason)


@router.post("/non-conformances/{ncr_id}/not-a-non-conformance")
def not_a_nonconformance(ncr_id: str, body: ReasonBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.not_a_nonconformance(principal, ncr_id, body.reason)


@router.post("/non-conformances/{ncr_id}/corrections")
def correct_ncr(ncr_id: str, body: CorrectionBody, principal: Principal = Depends(get_principal)) -> dict:
    return nonconformances_service.correct_ncr(
        principal,
        ncr_id,
        body.field,
        body.new_value,
        body.reason,
    )
