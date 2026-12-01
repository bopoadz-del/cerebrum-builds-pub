"""Declared models for every capability this platform ships.

Each model is the product's own contract: ``FIELDS`` are the domain fields the
capability accepts, ``CONSTRAINTS`` says which are required and which carry a
closed vocabulary, and ``ENTITY`` names the table the route persists to. The
Factory probes (and the emitted suites) build a payload from these declarations,
so a handler must accept what its model declares.

Nothing here carries program content: track material lives in YAML domain packs.
"""

from __future__ import annotations

from typing import Any, Dict, List, Type

#: The status vocabulary shared by the operator-facing records.
STATUSES = ["draft", "active", "archived"]


def _model(capability_id: str, fields: List[str], required: List[str] | None = None,
           enums: Dict[str, List[Any]] | None = None) -> Type:
    """Build a capability model class with the Factory's declared attributes."""
    required = required or []
    enums = enums or {}
    constraints: Dict[str, Dict[str, Any]] = {}
    for name in fields:
        rule: Dict[str, Any] = {}
        if name in required:
            rule["required"] = True
        if name in enums:
            rule["allowed_values"] = list(enums[name])
        if rule:
            constraints[name] = rule
    attrs: Dict[str, Any] = {
        "__annotations__": {name: str for name in fields},
        "FIELDS": list(fields),
        "CONSTRAINTS": constraints,
        "ENTITY": capability_id.replace("-", "_"),
        "CAPABILITY_ID": capability_id,
    }
    return type(capability_id.title().replace("_", "") + "Model", (), attrs)


_MODEL_SPECS: Dict[str, Dict[str, Any]] = {
    # Program kernel and authoring capabilities.
    "track_schema_kernel": {
        "fields": ["title", "track_id", "track_yaml", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "program_calendar": {
        "fields": ["title", "track_id", "start_date", "length_weeks", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "rubric_grading": {
        "fields": ["title", "track_id", "memo_scores", "defense_results",
                   "capstone_status", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "capstone_status": ["ACCEPT", "REVISE", "PENDING"]},
    },
    "session_modes_and_prompts": {
        "fields": ["title", "track_id", "week", "session_kind", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "session_kind": ["framework", "case_prep", "case_class",
                                   "lab", "exam"]},
    },
    "domain_packs_and_reference_build": {
        "fields": ["title", "pack_id", "output_path", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "single_file_tool_skill_generator_lint": {
        "fields": ["title", "tool_name", "storage_key", "html", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "export_backup_restore": {
        "fields": ["title", "track_id", "operation", "enrolment_state",
                   "backup_text", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES, "operation": ["export", "restore"]},
    },
    # Store-backed platform capabilities.
    "store_block_and_quality_gates": {
        "fields": ["title", "block_id", "code", "version", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "audit": {
        "fields": ["title", "message", "resource_type", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "auth": {
        "fields": ["title", "token", "role", "permission", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "code": {
        "fields": ["title", "code", "language", "operation", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "operation": ["analyze", "execute"],
                  "language": ["python", "javascript"]},
    },
    "education_v2": {
        "fields": ["title", "text", "document_type", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "image": {
        "fields": ["title", "file_path", "operation", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "operation": ["metadata", "analyze", "extract_text",
                                "detect_objects"]},
    },
    "ocr": {
        "fields": ["title", "file_path", "languages", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "pdf": {
        "fields": ["title", "file_path", "operation", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "operation": ["extract_text", "extract_tables"]},
    },
    "program_engine": {
        "fields": ["title", "operation", "track_id", "track_yaml", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "operation": ["load_track", "session_prompt", "defense_prompt",
                                "jury_prompt", "markdown", "restore"]},
    },
    "skills": {
        "fields": ["title", "action", "deliverable", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "storage": {
        "fields": ["title", "filename", "content", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "version": {
        "fields": ["title", "block_id", "version", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES},
    },
    "web": {
        "fields": ["title", "url", "operation", "status"],
        "required": ["title"],
        "enums": {"status": STATUSES,
                  "operation": ["fetch", "extract_text", "extract_links"]},
    },
}


MODELS: Dict[str, Type] = {
    capability_id: _model(capability_id, **spec)
    for capability_id, spec in _MODEL_SPECS.items()
}

#: Every persisted entity, in capability order.
ENTITIES: List[str] = [cls.ENTITY for cls in MODELS.values()]
