"""Dated administrative defaults, project specification overrides and the stricter applicable figure."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from ..clock import parse_iso, today, today_iso
from ..errors import unprocessable
from .exact import decimal

# key: (default, source, direction where larger means stricter, low, high, integer_only)
DEFAULTS: dict[str, dict[str, Any]] = {
    "striking_floor_hours": {"value": Decimal("12"), "source": "BS 8110, as recorded", "stricter": "max", "low": Decimal("0.5"), "high": Decimal("240"), "int": False},
    "striking_floor_special_hours": {"value": Decimal("8"), "source": "owner's rule", "stricter": "max", "low": Decimal("0.5"), "high": Decimal("240"), "int": False},
    "striking_surface_min_nmm2": {"value": Decimal("3.0"), "source": "CIRIA, as recorded", "stricter": "max", "low": Decimal("0"), "high": Decimal("30"), "int": False},
    "maturity_datum_c": {"value": Decimal("-10"), "source": "Nurse-Saul method", "stricter": "max", "low": Decimal("-30"), "high": Decimal("30"), "int": False},
    "maturity_reference_c": {"value": Decimal("20"), "source": "general practice", "stricter": "max", "low": Decimal("1"), "high": Decimal("60"), "int": False},
    "maturity_a_days": {"value": Decimal("4.0"), "source": "ACI 209R, Type I cement, moist cured", "stricter": "max", "low": Decimal("0.01"), "high": Decimal("100"), "int": False},
    "maturity_b": {"value": Decimal("0.85"), "source": "ACI 209R, Type I cement, moist cured", "stricter": "max", "low": Decimal("0.001"), "high": Decimal("1"), "int": False},
    "mass_core_limit_c": {"value": Decimal("70"), "source": "site experience, no standard named", "stricter": "min", "low": Decimal("30"), "high": Decimal("100"), "int": False},
    "mass_diff_limit_c": {"value": Decimal("20"), "source": "site experience, no standard named", "stricter": "min", "low": Decimal("1"), "high": Decimal("60"), "int": False},
    "volume_minor_percent": {"value": Decimal("10"), "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md", "stricter": "min", "low": Decimal("0.1"), "high": Decimal("100"), "int": False},
    "volume_major_percent": {"value": Decimal("10"), "source": "document:2_ENCODED_DATA_CONCRETE_POURS.md", "stricter": "min", "low": Decimal("0.1"), "high": Decimal("100"), "int": False},
    "acceptance_single_delta": {"value": Decimal("3.5"), "source": "ACI 318-19, 26.12.3.1", "stricter": "max", "low": Decimal("0.01"), "high": Decimal("20"), "int": False},
    "acceptance_single_ratio": {"value": Decimal("0.90"), "source": "ACI 318-19, 26.12.3.1", "stricter": "max", "low": Decimal("0.01"), "high": Decimal("1"), "int": False},
    "acceptance_age_days": {"value": Decimal("28"), "source": "ACI 318-19", "stricter": "max", "low": Decimal("1"), "high": Decimal("365"), "int": True},
}
SETTING_KEYS = list(DEFAULTS)

# Concrete defect severity and required action from File 2.
DEFECT_DEFAULTS: list[tuple[str, str, str]] = [
    ("Exposed reinforcement", "Critical", "stop work in the area; the Engineer reviews before anything goes on"),
    ("Corroded reinforcement", "Critical", "stop work in the area; the Engineer reviews before anything goes on"),
    ("Visible crack", "Major", "repair before the next pour; record it with photos"),
    ("Honeycombing", "Major", "repair before the next pour; record it with photos"),
    ("Spalling", "Major", "repair before the next pour; record it with photos"),
    ("Void", "Major", "repair before the next pour; record it with photos"),
    ("Delamination", "Major", "repair before the next pour; record it with photos"),
    ("Efflorescence", "Minor", "add to the snag list; clear it before completion"),
    ("Surface scaling", "Minor", "add to the snag list; clear it before completion"),
    ("Cold joint", "Minor", "add to the snag list; clear it before completion"),
]
DEFECT_DEFAULT_SOURCE = "document:2_ENCODED_DATA_CONCRETE_POURS.md"


def _date_text(value: Any) -> str:
    if value in (None, ""):
        return today_iso()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()[:10]).isoformat()
        except ValueError:
            parse_iso(value, "effective_from")
    raise unprocessable("effective_from must be a date", "effective_from")


def validate_setting(key: Any, value: Any, source: Any) -> tuple[str, Decimal, str]:
    if key not in DEFAULTS:
        raise unprocessable(f"key must be one of: {', '.join(SETTING_KEYS)}", "key")
    if not isinstance(source, str) or not source.strip():
        raise unprocessable("source is required: name where the figure comes from", "source")
    if source.strip().lower() in ("unknown", "not given", "none", "n/a"):
        raise unprocessable("source must name the document or rule the figure comes from", "source")
    d = decimal(value, "value")
    spec = DEFAULTS[key]
    if d < spec["low"] or d > spec["high"]:
        raise unprocessable(f"value for {key} must be from {spec['low']} to {spec['high']}", "value")
    if spec["int"] and d != d.to_integral_value():
        raise unprocessable(f"value for {key} must be a whole number", "value")
    return key, d, source.strip()


def _latest_per_key(rows: list[dict[str, Any]], as_of: str) -> dict[str, dict[str, Any]]:
    chosen: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: (r.get("effective_from") or "", r.get("version") or 0)):
        if (row.get("effective_from") or "0000-00-00") > as_of:
            continue
        key = row.get("key")
        if key in DEFAULTS:
            chosen[key] = row
    return chosen


def resolve_settings(customer_id: str, project_id: Optional[str] = None, as_of: Optional[str] = None) -> dict[str, dict[str, Any]]:
    from ..store import store
    day = _date_text(as_of)
    admin_rows = store().read("limit_settings", {"customer_id": customer_id}) if customer_id else []
    admin = _latest_per_key(admin_rows, day)
    project_rows = store().read("project_settings", {"customer_id": customer_id, "project_id": project_id}) if project_id else []
    project = _latest_per_key(project_rows, day)
    out: dict[str, dict[str, Any]] = {}
    for key, spec in DEFAULTS.items():
        general = {
            "value": spec["value"], "source": spec["source"], "version": 0, "effective_from": "1900-01-01",
            "from": "builtin", "changed_by": None, "key": key,
        }
        if key in admin:
            row = admin[key]
            general = {"value": decimal(row["value"], key), "source": row["source"], "version": row.get("version", 0),
                       "effective_from": row.get("effective_from"), "from": "admin", "changed_by": row.get("changed_by"),
                       "key": key}
        chosen = dict(general)
        project_value = None
        if key in project:
            prow = project[key]
            project_value = {"value": decimal(prow["value"], key), "source": prow["source"],
                             "version": prow.get("version", 0), "effective_from": prow.get("effective_from"),
                             "changed_by": prow.get("changed_by")}
            gv, pv = general["value"], project_value["value"]
            stricter = (spec["stricter"] == "max" and pv > gv) or (spec["stricter"] == "min" and pv < gv)
            if stricter:
                chosen = {"value": pv, "source": project_value["source"], "version": project_value["version"],
                          "effective_from": project_value["effective_from"], "from": "project",
                          "changed_by": project_value["changed_by"], "key": key}
        chosen["general"] = {"value": general["value"], "source": general["source"], "version": general["version"], "from": general["from"]}
        chosen["project_override"] = project_value
        out[key] = chosen
    return out


def value_of(resolved: dict[str, dict[str, Any]], key: str) -> Decimal:
    return resolved[key]["value"]


def provenance(resolved: dict[str, dict[str, Any]], keys: Optional[list[str]] = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(defaults_used, overrides_used) with the source of every figure."""
    defaults: list[dict[str, Any]] = []
    overrides: list[dict[str, Any]] = []
    for key in (keys or list(resolved)):
        item = resolved[key]
        entry = {"key": key, "value": str(item["value"]), "source": item["source"], "from": item["from"]}
        if item["from"] == "builtin":
            defaults.append(entry)
        else:
            overrides.append({**entry, "version": item.get("version"), "effective_from": item.get("effective_from")})
    return defaults, overrides


def defect_entry(customer_id: str, defect_type: str, t: Any = None) -> dict[str, Any]:
    from ..store import store
    wanted = (defect_type or "").strip().lower()
    reader = t if t is not None else store()
    rows = reader.read("defect_table", {"customer_id": customer_id}) if customer_id else []
    matches = [r for r in rows if str(r.get("defect_name") or "").strip().lower() == wanted]
    if matches:
        row = sorted(matches, key=lambda r: (r.get("version") or 0, r.get("created_at") or ""))[-1]
        return {"severity": row["severity"], "action": row["action"], "source": row["source"], "version": row.get("version", 1)}
    for name, severity, action in DEFECT_DEFAULTS:
        if name.lower() == wanted:
            return {"severity": severity, "action": action, "source": DEFECT_DEFAULT_SOURCE, "version": 0}
    return {"severity": "UNKNOWN", "action": "UNKNOWN", "source": "not in the defect table", "version": 0}


def validate_defect_change(defect_name: Any, severity: Any, action: Any, source: Any) -> tuple[str, str, str, str]:
    if not isinstance(defect_name, str) or not defect_name.strip():
        raise unprocessable("defect_name is required", "defect_name")
    if severity not in ("Critical", "Major", "Minor"):
        raise unprocessable("severity must be one of: Critical, Major, Minor", "severity")
    if not isinstance(action, str) or not action.strip():
        raise unprocessable("action is required", "action")
    if not isinstance(source, str) or not source.strip():
        raise unprocessable("source is required", "source")
    return defect_name.strip(), severity, action.strip(), source.strip()
