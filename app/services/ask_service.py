"""Ask CON101: answers only from the caller's permitted records, with citations and general formulas."""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings
from app.core import roles
from app.core.auth import Principal, require_permission
from app.core.errors import unavailable
from app.db import repo
from app.integrations import chat_adapter, formula_adapter
from app.services import corrections_service

_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "of", "on", "in", "to", "by", "from", "at", "as", "with",
    "is", "are", "was", "were", "be", "been", "being", "have", "has", "had", "do", "does", "did",
    "can", "could", "would", "should", "will", "shall", "may", "might", "must",
    "i", "we", "you", "it", "its", "this", "that", "these", "those", "there", "here",
    "what", "which", "who", "whom", "whose", "when", "where", "why", "how", "many", "much",
    "show", "list", "give", "me", "please", "tell", "about", "any", "all", "current", "currently",
    "record", "records", "recorded", "register", "customer", "own", "our", "my", "us",
    "pour", "pours", "inspection", "inspections", "request", "requests", "temperature", "temperatures",
    "reading", "readings", "removal", "removals", "formwork", "cylinder", "cylinders", "set", "sets",
    "break", "breaks", "strength", "non", "conformance", "conformances", "nonconformance", "nonconformances",
    "ncr", "ncrs", "defect", "defects", "average", "mean", "days", "day", "between", "cast", "casting",
}

_TYPE_KEYWORDS = {
    "pour": ("pour", "pours"),
    "inspection": ("inspection", "inspections"),
    "reading": ("temperature", "temperatures", "reading", "readings"),
    "removal": ("removal", "removals", "formwork"),
    "cylinder": ("cylinder", "cylinders", "break", "breaks"),
    "non_conformance": ("non-conformance", "non-conformances", "nonconformance", "nonconformances", "ncr", "ncrs", "defect", "defects"),
}

_SUGGESTIONS = [
    "What pours are recorded for this customer?",
    "Show inspection requests for pour P-001",
    "What temperature readings are recorded for pour P-001?",
    "What is the average concrete temperature for pour P-001?",
    "How many days between casting and a break for pour P-001?",
    "Which non-conformances are open for this customer?",
    "Convert 100 mm to m",
    "What is 12.5 * 4?",
    "How many days between 2024-01-01 and 2024-01-08?",
]

_TOKEN = re.compile(r"[a-z0-9][a-z0-9._/-]*")


def _normal(text: str) -> str:
    return " ".join((text or "").lower().split())


def _tokens(question: str, type_groups: set[str]) -> list[str]:
    type_words = set()
    for group in type_groups:
        type_words.update(_TYPE_KEYWORDS.get(group, ()))
    found: list[str] = []
    for token in _TOKEN.findall(_normal(question)):
        if token in _STOPWORDS or token in type_words:
            continue
        if token not in found:
            found.append(token)
    return found


def _type_groups(question: str) -> set[str]:
    lowered = _normal(question)
    groups = set()
    for group, words in _TYPE_KEYWORDS.items():
        if any(re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", lowered) for word in words):
            groups.add(group)
    return groups


def _citation(record_type: str, record_id: str, pour: dict[str, Any] | None, label: str) -> dict[str, Any]:
    pour_id = pour["id"] if pour else None
    pour_ref = pour["reference"] if pour else ""
    human = f"{label} (record {record_id})" + (f" on pour {pour_ref}" if pour_ref else "")
    return {
        "record_type": record_type,
        "record_id": record_id,
        "pour_id": pour_id,
        "pour_reference": pour_ref,
        "label": label,
        "citation": human,
    }


def _try_general_formula(question: str) -> dict[str, Any] | None:
    text = question.strip()
    lowered = _normal(text)
    # Days between two explicit dates.
    match = re.search(
        r"(\d{4}-\d{2}-\d{2})\s+(?:and|to)\s+(\d{4}-\d{2}-\d{2})",
        lowered,
    )
    if match and "day" in lowered:
        try:
            result = formula_adapter.run_general(
                "calendar_date_step",
                {"start_date": match.group(1), "end_date": match.group(2)},
            )
            days = result.get("execution_result")
            return {
                "answer": f"There are {days} days between {match.group(1)} and {match.group(2)}.",
                "citations": [],
                "suggestions": [],
                "context_rows": [],
                "_matched": True,
            }
        except Exception:  # noqa: BLE001
            return None
    # Unit conversion.
    match = re.search(
        r"(?:convert\s+)?(-?\d+(?:\.\d+)?)\s*([a-zA-Z][a-zA-Z0-9/²³^]*)\s+(?:to|into|in)\s+([a-zA-Z][a-zA-Z0-9/²³^]*)",
        text,
        re.IGNORECASE,
    )
    if match and not any(word in lowered for word in ("pour", "inspection", "temperature", "reading", "non-conformance")):
        try:
            result = formula_adapter.run_general(
                "pe_unit_convert",
                {
                    "value": float(match.group(1)),
                    "from_unit": match.group(2),
                    "to_unit": match.group(3),
                },
            )
            value = result.get("execution_result")
            unit = result.get("unit") or match.group(3)
            return {
                "answer": f"{match.group(1)} {match.group(2)} = {value:g} {unit}.",
                "citations": [],
                "suggestions": [],
                "context_rows": [],
                "_matched": True,
            }
        except Exception:  # noqa: BLE001
            return None
    # One arithmetic step.
    match = re.search(
        r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*([+\-*/xX])\s*(-?\d+(?:\.\d+)?)(?![\w.])",
        text,
    )
    if match and not re.search(r"\d{4}-\d{2}-\d{2}", text) and not any(
        word in lowered
        for word in ("pour", "inspection", "temperature", "reading", "non-conformance", "cylinder", "break", "removal")
    ):
        symbol = match.group(2)
        operator = {"+": "add", "-": "subtract", "*": "multiply", "x": "multiply", "X": "multiply", "/": "divide"}[symbol]
        try:
            result = formula_adapter.run_general(
                "arithmetic_step",
                {
                    "operator": operator,
                    "a": float(match.group(1)),
                    "b": float(match.group(3)),
                },
            )
            value = result.get("execution_result")
            return {
                "answer": f"{match.group(1)} {symbol} {match.group(3)} = {value:g}.",
                "citations": [],
                "suggestions": [],
                "context_rows": [],
                "_matched": True,
            }
        except Exception:  # noqa: BLE001
            return None
    return None


def _rows(principal: Principal) -> dict[str, Any]:
    customer_id = principal.customer_id
    return {
        "pours": repo.customer_rows("pours", customer_id),
        "inspections": repo.customer_rows("inspections", customer_id),
        "readings": repo.customer_rows("temperature_readings", customer_id),
        "removals": repo.customer_rows("removal_requests", customer_id),
        "sets": repo.customer_rows("cylinder_sets", customer_id),
        "breaks": repo.customer_rows("cylinder_breaks", customer_id),
        "ncrs": repo.customer_rows("non_conformances", customer_id),
    }


def _pour_map(pours: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in pours}


def _try_average(question: str, data: dict[str, Any]) -> dict[str, Any] | None:
    lowered = _normal(question)
    if not any(word in lowered for word in ("average", "mean")):
        return None
    if not any(word in lowered for word in ("temperature", "temperatures", "reading", "readings")):
        return None
    groups = _type_groups(question)
    tokens = _tokens(question, groups)
    pours = data["pours"]
    matches = []
    if tokens:
        for pour in pours:
            blob = _normal(f"{pour['reference']} {pour['element']} {pour['location']} {pour['mix']}")
            if any(token in blob for token in tokens):
                matches.append(pour)
    elif len(pours) == 1:
        matches = pours[:]
    if not matches:
        return _no_answer(question)
    pour = matches[0]
    readings = [row for row in data["readings"] if row.get("pour_id") == pour["id"]]
    if not readings:
        return _no_answer(question)
    ambient = "ambient" in lowered
    field = "ambient_temp_c" if ambient else "concrete_temp_c"
    values = [float(row[field]) for row in readings if row.get(field) is not None]
    if not values:
        return _no_answer(question)
    try:
        total = 0.0
        for value in values:
            step = formula_adapter.run_general(
                "arithmetic_step",
                {"operator": "add", "a": total, "b": value, "a_unit": "degC", "b_unit": "degC"},
            )
            total = float(step.get("execution_result"))
        average_step = formula_adapter.run_general(
            "arithmetic_step",
            {"operator": "divide", "a": total, "b": len(values), "a_unit": "degC"},
        )
        average = float(average_step.get("execution_result"))
    except Exception:  # noqa: BLE001
        average = sum(values) / len(values)
    citations = [_citation("pour", pour["id"], pour, f"Pour {pour['reference']}")]
    for row in readings:
        label = f"Temperature reading at {row['point']}"
        citations.append(
            {
                "record_type": "temperature_reading",
                "record_id": row["id"],
                "pour_id": pour["id"],
                "pour_reference": pour["reference"],
                "label": label,
                "citation": f"{label} (record {row['id']}) on pour {pour['reference']}",
            }
        )
    kind_word = "ambient" if ambient else "concrete"
    answer = (
        f"The average {kind_word} temperature of the {len(values)} readings on pour "
        f"{pour['reference']} is {average:.2f} degrees C."
    )
    context_rows = [
        {
            "record_type": "temperature_reading_average",
            "pour_reference": pour["reference"],
            "pour_id": pour["id"],
            "reading_count": len(values),
            "average_temperature_c": round(average, 4),
        }
    ]
    return {
        "answer": answer,
        "citations": citations,
        "suggestions": [],
        "context_rows": context_rows,
        "_matched": True,
    }


def _try_cast_to_break_days(question: str, data: dict[str, Any]) -> dict[str, Any] | None:
    lowered = _normal(question)
    if "day" not in lowered or "break" not in lowered:
        return None
    if not any(word in lowered for word in ("cast", "casting")):
        return None
    tokens = _tokens(question, {"cylinder"})
    pours = data["pours"]
    pour_by_id = _pour_map(pours)
    matched_pours = set()
    if tokens:
        for pour in pours:
            blob = _normal(f"{pour['reference']} {pour['element']} {pour['location']} {pour['mix']}")
            if any(token in blob for token in tokens):
                matched_pours.add(pour["id"])
        if not matched_pours:
            return _no_answer(question)
    else:
        matched_pours = set(pour_by_id)
    results = []
    citations = []
    context_rows = []
    for break_row in data["breaks"]:
        if not bool(break_row.get("active")):
            continue
        cylinder_set = next((s for s in data["sets"] if s["id"] == break_row.get("set_id")), None)
        if cylinder_set is None:
            continue
        if matched_pours and cylinder_set.get("pour_id") not in matched_pours:
            continue
        pour = pour_by_id.get(cylinder_set.get("pour_id"))
        try:
            result = formula_adapter.run_general(
                "calendar_date_step",
                {
                    "start_date": repo.as_text(cylinder_set["cast_date"]),
                    "end_date": repo.as_text(break_row["break_date"]),
                },
            )
            days = result.get("execution_result")
        except Exception:  # noqa: BLE001
            continue
        results.append((pour, cylinder_set, break_row, days))
        pour_ref = pour["reference"] if pour else "unknown pour"
        citations.append(
            {
                "record_type": "cylinder_break",
                "record_id": break_row["id"],
                "pour_id": pour["id"] if pour else None,
                "pour_reference": pour_ref,
                "label": f"Cylinder break on cylinder {break_row['cylinder_number']}",
                "citation": f"Cylinder break (record {break_row['id']}) on pour {pour_ref}",
            }
        )
        context_rows.append(
            {
                "record_type": "cylinder_break",
                "pour_reference": pour_ref,
                "set_id": cylinder_set["id"],
                "break_id": break_row["id"],
                "cast_date": repo.as_text(cylinder_set["cast_date"]),
                "break_date": repo.as_text(break_row["break_date"]),
                "days_between": days,
            }
        )
    if not results:
        return _no_answer(question)
    parts = []
    for pour, cylinder_set, break_row, days in results[:10]:
        pour_ref = pour["reference"] if pour else "unknown pour"
        parts.append(
            f"{days} days between casting on {repo.as_text(cylinder_set['cast_date'])} and break on "
            f"{repo.as_text(break_row['break_date'])} for pour {pour_ref}"
        )
    answer = "; ".join(parts) + "."
    return {
        "answer": answer,
        "citations": citations,
        "suggestions": [],
        "context_rows": context_rows,
        "_matched": True,
    }


def _build_documents(data: dict[str, Any]) -> list[dict[str, Any]]:
    pour_by_id = _pour_map(data["pours"])
    docs: list[dict[str, Any]] = []

    def add(group: str, record_type: str, row: dict[str, Any], pour_id: str | None, search: str, line: str, context: dict[str, Any]) -> None:
        pour = pour_by_id.get(pour_id) if pour_id else None
        pour_ref = pour["reference"] if pour else ""
        label = line[:160]
        docs.append(
            {
                "group": group,
                "record_type": record_type,
                "record_id": row["id"],
                "pour_id": pour_id,
                "pour_reference": pour_ref,
                "search": _normal(search),
                "line": line,
                "context": context,
                "citation": _citation(record_type, row["id"], pour, label),
            }
        )

    for row in data["pours"]:
        search = f"{row['reference']} {row['element']} {row['location']} {row['mix']} {row['stage']} {repo.as_text(row['planned_date'])}"
        line = (
            f"Pour {row['reference']}: element {row['element']}, location {row['location']}, mix {row['mix']}, "
            f"planned {repo.as_text(row['planned_date'])}, stage {row['stage']}"
        )
        add("pour", "pour", row, row["id"], search, line, {"pour_id": row["id"], "reference": row["reference"], "stage": row["stage"], "element": row["element"]})
    for row in data["inspections"]:
        pour = pour_by_id.get(row["pour_id"])
        pour_ref = pour["reference"] if pour else ""
        search = f"{row['element']} {row['stage']} {row['status']} {row.get('decision_reason') or ''} {repo.as_text(row.get('raised_at') or '')} {repo.as_text(row.get('decided_at') or '')} {pour_ref}"
        line = (
            f"Inspection request {row['id']} on pour {pour_ref}: element {row['element']}, stage {row['stage']}, "
            f"status {row['status']}" + (f", reason {row['decision_reason']}" if row.get("decision_reason") else "")
        )
        add("inspection", "inspection", row, row["pour_id"], search, line, {"inspection_id": row["id"], "pour_id": row["pour_id"], "pour_reference": pour_ref, "status": row["status"], "element": row["element"], "stage": row["stage"]})
    for row in data["readings"]:
        pour = pour_by_id.get(row["pour_id"])
        pour_ref = pour["reference"] if pour else ""
        search = f"{row['point']} {repo.as_text(row['concrete_temp_c'])} {repo.as_text(row['ambient_temp_c'])} {repo.as_text(row['taken_at'])} {pour_ref}"
        line = (
            f"Temperature reading {row['id']} on pour {pour_ref} at {row['point']} on {repo.as_text(row['taken_at'])}: "
            f"concrete {repo.as_number(row['concrete_temp_c'])} C, ambient {repo.as_number(row['ambient_temp_c'])} C"
        )
        add("reading", "temperature_reading", row, row["pour_id"], search, line, {"reading_id": row["id"], "pour_id": row["pour_id"], "pour_reference": pour_ref, "point": row["point"], "taken_at": repo.as_text(row["taken_at"]), "concrete_temp_c": repo.as_number(row["concrete_temp_c"]), "ambient_temp_c": repo.as_number(row["ambient_temp_c"])})
    for row in data["removals"]:
        pour = pour_by_id.get(row["pour_id"])
        pour_ref = pour["reference"] if pour else ""
        search = f"{row['element']} {row['status']} {row['reason']} {row.get('decision_reason') or ''} {pour_ref}"
        line = f"Formwork removal request {row['id']} on pour {pour_ref} for element {row['element']}: {row['status']}, reason {row['reason']}"
        add("removal", "removal_request", row, row["pour_id"], search, line, {"removal_id": row["id"], "pour_id": row["pour_id"], "pour_reference": pour_ref, "status": row["status"], "element": row["element"], "reason": row["reason"]})
    for row in data["sets"]:
        pour = pour_by_id.get(row["pour_id"])
        pour_ref = pour["reference"] if pour else ""
        search = f"{repo.as_text(row['cast_date'])} {row['status']} {repo.as_text(row['required_strength_mpa'])} {row['break_ages_days']} {pour_ref}"
        line = (
            f"Cylinder set {row['id']} on pour {pour_ref}: cast {repo.as_text(row['cast_date'])}, "
            f"{row['cylinder_count']} cylinders, required {repo.as_number(row['required_strength_mpa'])} MPa, status {row['status']}"
        )
        add("cylinder", "cylinder_set", row, row["pour_id"], search, line, {"cylinder_set_id": row["id"], "pour_id": row["pour_id"], "pour_reference": pour_ref, "status": row["status"], "cast_date": repo.as_text(row["cast_date"]), "required_strength_mpa": repo.as_number(row["required_strength_mpa"])})
    for row in data["breaks"]:
        cylinder_set = next((s for s in data["sets"] if s["id"] == row.get("set_id")), None)
        if cylinder_set is None:
            continue
        pour = pour_by_id.get(cylinder_set.get("pour_id"))
        pour_ref = pour["reference"] if pour else ""
        search = f"cylinder {row['cylinder_number']} strength {repo.as_text(row['strength_mpa'])} {repo.as_text(row['break_date'])} {pour_ref} {repo.as_text(cylinder_set['cast_date'])}"
        active = "current" if bool(row.get("active")) else "replaced"
        line = (
            f"Cylinder break {row['id']} on pour {pour_ref} for cylinder {row['cylinder_number']} "
            f"({active}): {repo.as_number(row['strength_mpa'])} MPa on {repo.as_text(row['break_date'])}"
        )
        add("cylinder", "cylinder_break", row, cylinder_set.get("pour_id"), search, line, {"break_id": row["id"], "cylinder_set_id": row["set_id"], "pour_id": cylinder_set.get("pour_id"), "pour_reference": pour_ref, "cylinder_number": row["cylinder_number"], "strength_mpa": repo.as_number(row["strength_mpa"]), "break_date": repo.as_text(row["break_date"]), "active": bool(row.get("active"))})
    for row in data["ncrs"]:
        pour = pour_by_id.get(row["pour_id"])
        pour_ref = pour["reference"] if pour else ""
        search = f"{row['requirement']} {row['kind']} {row['status']} {row.get('corrective_action') or ''} {row.get('decision_reason') or ''} {pour_ref}"
        line = (
            f"Non-conformance {row['id']} on pour {pour_ref} ({row['kind']}, {row['status']}): "
            f"{row['requirement']}" + (f"; corrective action: {row['corrective_action']}" if row.get("corrective_action") else "")
        )
        add("non_conformance", "non_conformance", row, row["pour_id"], search, line, {"ncr_id": row["id"], "pour_id": row["pour_id"], "pour_reference": pour_ref, "kind": row["kind"], "status": row["status"], "requirement": row["requirement"]})
    return docs


def _no_answer(question: str) -> dict[str, Any]:
    return {
        "answer": "I do not know. I can answer questions about the pours, inspection requests, temperature readings, removal approvals, cylinder breaks and non-conformances recorded for your customer, and general arithmetic, unit conversions and day counts.",
        "citations": [],
        "suggestions": list(_SUGGESTIONS),
        "_matched": False,
    }


def ask(principal: Principal, question: str) -> dict[str, Any]:
    require_permission(principal, roles.ASK)
    try:
        settings.chat_timeout_seconds()
    except ValueError as exc:
        raise unavailable(str(exc)) from exc
    clean_question = repo.require_text(question, "question")
    repo.ensure_ready()
    data = _rows(principal)

    average = _try_average(clean_question, data)
    if average is not None:
        return _finish(clean_question, average)

    cast_days = _try_cast_to_break_days(clean_question, data)
    if cast_days is not None:
        return _finish(clean_question, cast_days)

    general = _try_general_formula(clean_question)
    if general is not None:
        return _finish(clean_question, general)

    groups = _type_groups(clean_question)
    tokens = _tokens(clean_question, groups)
    docs = _build_documents(data)
    selected = [doc for doc in docs if (not groups or doc["group"] in groups)]
    matches: list[dict[str, Any]] = []
    if tokens:
        for doc in selected:
            score = 0
            for token in tokens:
                if token in doc["search"]:
                    score += 1
                    if token == _normal(doc.get("pour_reference") or ""):
                        score += 2
            if score > 0:
                matches.append({**doc, "_score": score})
        matches.sort(key=lambda item: (-item["_score"], item["record_type"], item["record_id"]))
    elif groups:
        matches = selected[:]
    if not matches:
        return _finish(clean_question, _no_answer(clean_question))

    matches = matches[:30]
    citations = [doc["citation"] for doc in matches]
    lines = []
    for index, doc in enumerate(matches, start=1):
        lines.append(f"[{index}] {doc['line']}.")
    lead = f"Here is what the records hold ({len(matches)} matching record{'s' if len(matches) != 1 else ''}):"
    answer = lead + "\n" + "\n".join(lines)
    context_rows = [doc["context"] for doc in matches]
    return _finish(
        clean_question,
        {
            "answer": answer,
            "citations": citations,
            "suggestions": [],
            "context_rows": context_rows,
        },
    )


def _finish(question: str, result: dict[str, Any]) -> dict[str, Any]:
    context_rows = result.get("context_rows") or []
    answer = result["answer"]
    if context_rows:
        phrased = chat_adapter.phrase(question, context_rows, answer)
        answer = phrased.get("text") or answer
    return {
        "answer": answer,
        "citations": result.get("citations") or [],
        "suggestions": result.get("suggestions") or [],
    }
