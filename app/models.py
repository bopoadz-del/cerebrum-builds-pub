"""Capability models: one record class per capability.

Every class declares the fields its capability accepts (``FIELDS``), the
constraints those fields carry (``CONSTRAINTS``: required, allowed_values,
min/max) and the entity it persists to (``ENTITY`` -- the capability id, which
is also the alembic table name). ``to_dict`` always exposes ``id``: ``None``
until stored, the store's identifier afterwards.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, ClassVar, Optional


@dataclass
class Record:
    """Base for every capability record."""

    id: Optional[int] = None

    ENTITY: ClassVar[str] = ""
    FIELDS: ClassVar[tuple[str, ...]] = ()
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id}
        for name in self.FIELDS:
            out[name] = getattr(self, name, None)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Record":
        values: dict[str, Any] = {}
        if data.get("id") is not None:
            values["id"] = int(data["id"])
        for name in cls.FIELDS:
            if name in data:
                values[name] = data[name]
        return cls(**values)

    @classmethod
    def required_fields(cls) -> list[str]:
        return [n for n, c in cls.CONSTRAINTS.items() if c.get("required")]

    @classmethod
    def allowed_values(cls, name: str) -> list[Any]:
        return list((cls.CONSTRAINTS.get(name) or {}).get("allowed_values") or [])

    @classmethod
    def validate(cls, payload: dict[str, Any]) -> tuple[str, str, list[Any]] | None:
        """The first rejection as (field, reason, allowed), else ``None``."""
        for name in cls.FIELDS:
            rules = cls.CONSTRAINTS.get(name) or {}
            value = payload.get(name)
            missing = value is None or (isinstance(value, str) and not value.strip())
            if rules.get("required") and missing:
                return (name, "missing_required", [])
            if missing:
                continue
            allowed = list(rules.get("allowed_values") or [])
            if allowed and value not in allowed:
                return (name, "not_allowed", allowed)
            low = rules.get("min")
            if low is not None:
                try:
                    if float(value) < float(low):
                        return (name, "below_minimum", [])
                except (TypeError, ValueError):
                    return (name, "not_a_number", [])
        return None


def _record(capability_id: str, fields: tuple[str, ...], constraints: dict[str, dict[str, Any]]):
    return type(
        capability_id,
        (Record,),
        {"ENTITY": capability_id, "FIELDS": fields, "CONSTRAINTS": constraints},
    )


@dataclass
class ProgramKernelTrackSchema(Record):
    title: str = "Program schema"
    track_id: str = ""
    schema_version: str = "track.v1"

    ENTITY: ClassVar[str] = "program_kernel_track_schema"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "schema_version")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "schema_version": {"allowed_values": ["track.v1"]},
    }


@dataclass
class SessionCalendar(Record):
    title: str = "Session calendar"
    start_date: str = "2026-01-05"
    length_weeks: int = 16

    ENTITY: ClassVar[str] = "session_calendar"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "start_date", "length_weeks")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "start_date": {"type": "date", "format": "date"},
        "length_weeks": {"min": 4},
    }


@dataclass
class RubricGrading(Record):
    title: str = "Rubric grade"
    scores: str = "18,19,20,17,16"
    defense_results: str = "PASS"
    capstone_status: str = "ACCEPT"

    ENTITY: ClassVar[str] = "rubric_grading"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "scores", "defense_results", "capstone_status")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "capstone_status": {"allowed_values": ["ACCEPT", "REVISE", "PENDING"]},
    }


@dataclass
class FacultyModesSessionPrompts(Record):
    title: str = "Faculty session prompt"
    track_id: str = ""
    week: int = 1
    session_kind: str = "framework"

    ENTITY: ClassVar[str] = "faculty_modes_session_prompts"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "week", "session_kind")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "week": {"min": 1},
        "session_kind": {
            "allowed_values": ["framework", "case_prep", "case_class", "lab", "exam"]
        },
    }


@dataclass
class DomainPacksCooCeo(Record):
    title: str = "Executive programs domain pack"
    pack_id: str = ""
    verify: bool = True

    ENTITY: ClassVar[str] = "domain_packs_coo_ceo"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "verify")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class SingleFileToolGeneratorLint(Record):
    title: str = "Single file tool"
    render: bool = True
    lint: bool = True

    ENTITY: ClassVar[str] = "single_file_tool_generator_lint"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "render", "lint")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class ExportBackupRestore(Record):
    title: str = "Program export"
    track_id: str = ""
    state: str = ""
    action_kind: str = "export"

    ENTITY: ClassVar[str] = "export_backup_restore"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "state", "action_kind")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "action_kind": {"allowed_values": ["export", "backup", "restore"]},
    }


@dataclass
class ProofNoHardwiring(Record):
    title: str = "No-hardwiring proof"
    scope: str = "all"

    ENTITY: ClassVar[str] = "proof_no_hardwiring"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "scope")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "scope": {"allowed_values": ["kernel", "factory", "all"]},
    }


@dataclass
class Audit(Record):
    title: str = "Audit entry"
    event: str = "capability.invoked"
    detail: str = "audit trail"

    ENTITY: ClassVar[str] = "audit"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "event", "detail")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Auth(Record):
    title: str = "Auth check"
    principal: str = "director"
    key: str = ""

    ENTITY: ClassVar[str] = "auth"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "principal", "key")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Code(Record):
    title: str = "Code analysis"
    language: str = "python"
    source: str = "value = 1"

    ENTITY: ClassVar[str] = "code"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "language", "source")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class EducationV2(Record):
    title: str = "Education check"
    learner: str = "learner-1"
    topic: str = "program"

    ENTITY: ClassVar[str] = "education_v2"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "learner", "topic")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Email(Record):
    title: str = "Reminder"
    recipient: str = "guest@example.com"
    body: str = "Session reminder"

    ENTITY: ClassVar[str] = "email"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "recipient", "body")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "recipient": {"type": "email", "format": "email"},
    }


@dataclass
class GoogleDrive(Record):
    title: str = "Drive material"
    folder: str = "program-materials"

    ENTITY: ClassVar[str] = "google_drive"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "folder")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Image(Record):
    title: str = "Image material"
    asset: str = "slide.png"

    ENTITY: ClassVar[str] = "image"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "asset")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Microsoft365(Record):
    title: str = "Microsoft 365 workspace"
    connection: str = "default"

    ENTITY: ClassVar[str] = "microsoft_365"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "connection")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Ocr(Record):
    title: str = "OCR material"
    document: str = "reading.pdf"

    ENTITY: ClassVar[str] = "ocr"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "document")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class OneDrive(Record):
    title: str = "OneDrive material"
    folder: str = "program-materials"

    ENTITY: ClassVar[str] = "onedrive"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "folder")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Pdf(Record):
    title: str = "PDF material"
    document: str = "reading.pdf"

    ENTITY: ClassVar[str] = "pdf"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "document")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class ProgramEngine(Record):
    title: str = "Program engine operation"
    operation: str = "overview"
    track_id: str = ""

    ENTITY: ClassVar[str] = "program_engine"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "operation")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {
        "title": {"required": True},
        "operation": {"allowed_values": ["overview", "session_prompt", "grade"]},
    }


@dataclass
class Storage(Record):
    title: str = "Stored material"
    filename: str = "program.md"
    content: str = "program material"

    ENTITY: ClassVar[str] = "storage"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "filename", "content")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Team(Record):
    title: str = "Cohort"
    cohort: str = "Cohort"
    owner: str = "director"

    ENTITY: ClassVar[str] = "team"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "cohort", "owner")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Validation(Record):
    title: str = "Validation run"
    subject: str = "program_engine"
    strict: bool = True

    ENTITY: ClassVar[str] = "validation"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "subject", "strict")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Version(Record):
    title: str = "Version pin"
    block_id: str = "program_engine"
    label: str = "1.0.0"

    ENTITY: ClassVar[str] = "version"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "block_id", "label")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


@dataclass
class Web(Record):
    title: str = "Web source"
    url: str = ""

    ENTITY: ClassVar[str] = "web"
    FIELDS: ClassVar[tuple[str, ...]] = ("title", "url")
    CONSTRAINTS: ClassVar[dict[str, dict[str, Any]]] = {"title": {"required": True}}


MODELS: dict[str, type[Record]] = {
    cls.ENTITY: cls
    for cls in (
        ProgramKernelTrackSchema,
        SessionCalendar,
        RubricGrading,
        FacultyModesSessionPrompts,
        DomainPacksCooCeo,
        SingleFileToolGeneratorLint,
        ExportBackupRestore,
        ProofNoHardwiring,
        Audit,
        Auth,
        Code,
        EducationV2,
        Email,
        GoogleDrive,
        Image,
        Microsoft365,
        Ocr,
        OneDrive,
        Pdf,
        ProgramEngine,
        Storage,
        Team,
        Validation,
        Version,
        Web,
    )
}

CAPABILITY_IDS: tuple[str, ...] = tuple(MODELS)


def model_for(capability_id: str) -> type[Record]:
    try:
        return MODELS[capability_id]
    except KeyError as exc:
        raise KeyError(f"unknown capability: {capability_id}") from exc


def jsonable(value: Any) -> Any:
    """A store-safe scalar: structured values travel as JSON text."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return json.dumps(value, sort_keys=True, default=str)
