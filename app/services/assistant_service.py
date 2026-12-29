"""Answers from the signed-in site team's own records, citing each record; says it does not know when nothing matches."""

from __future__ import annotations

import re
from typing import Any

from .. import clock
from .. import config
from .. import db as dbmod
from ..adapters import chat as chat_adapter
from ..security import Context
from . import concrete_math, records

SYSTEM_PROMPT = (
    "You answer a concrete site team's questions using only the record passages given. "
    "Cite every record reference you use. If the passages do not contain the answer, say I do not know "
    "and say what can be asked instead. Never offer a nearby record in place of the answer."
)

SUGGESTIONS = [
    "Which non-conformances are open?",
    "Which cylinder results are still awaited?",
    "What was the last pour in Level 2 slab, its volume and mix grade?",
    "What temperatures were recorded for P-014?",
]


def _citation(record_type: str, record_id: Any, reference: str, label: str) -> dict[str, Any]:
    return {"record_type": record_type, "record_id": record_id, "reference": reference, "label": label}


def _pour_line(p: dict[str, Any]) -> str:
    volume = p.get("volume_placed_m3") if p.get("volume_placed_m3") is not None else p.get("expected_volume_m3")
    kind = "placed" if p.get("volume_placed_m3") is not None else "expected"
    if volume is None:
        volume_text = "volume not recorded"
    else:
        volume_text = f"{kind} volume {records.dec_str(volume)} m3"
    return (
        f"{p.get('reference')} - {p.get('area_element')}, planned {p.get('planned_date')}, "
        f"mix grade {p.get('mix_grade')}, {volume_text}, state {p.get('state')}"
    )


def _answer_not_known(extra: str | None = None) -> dict[str, Any]:
    base = "I do not know: that is not in this site team's records."
    if extra:
        base += " " + extra
    base += " You can ask about pours, their volume, mix grade and temperatures, cylinder results still awaited, or open non-conformances."
    return {
        "answer": base,
        "citations": [],
        "not_known": True,
        "calculation": None,
        "suggestions": list(SUGGESTIONS),
    }


def _maybe_phrase(answer: str, citations: list[dict[str, Any]], passages: list[str]) -> str:
    if not config.kimi_api_key() or not citations:
        return answer
    prompt = "Record passages:\n" + "\n".join(f"- {p}" for p in passages) + f"\n\nQuestion answer to phrase: {answer}"
    result = chat_adapter.phrase(SYSTEM_PROMPT, prompt)
    if not result.get("ok"):
        return answer
    text = result.get("text") or ""
    references = {c["reference"] for c in citations if c.get("reference")}
    # Require every cited record reference to appear in the model's sentence.
    if text and all(ref in text for ref in references):
        return text
    return answer


def answer_question(db: Any, ctx: Context, question: str) -> dict[str, Any]:
    calculation = concrete_math.try_calculation(question)
    if calculation is not None:
        result = calculation["result"]
        answer = (
            f"Product calculation (not a record): {calculation['formula']} = {result} {calculation['unit']}."
        )
        return {
            "answer": answer,
            "citations": [],
            "not_known": False,
            "calculation": calculation,
            "suggestions": [],
        }

    low = question.lower().strip()
    sc = dbmod.scoped(db, ctx.site_team_id)
    pours = sc.read("pours", order="-id")
    ncrs = sc.read("non_conformances", order="-id")
    tests = sc.read("cylinder_tests", order="id")
    today = clock.today_site()
    pour_by_id = {p["id"]: p for p in pours}

    # Open non-conformances
    if any(word in low for word in ("non-conformance", "nonconformance", "non conformance", "ncr")):
        if any(word in low for word in ("open", "outstanding", "which", "list", "show", "current")) or "open" in low:
            open_ncrs = [n for n in ncrs if records.ncr_is_open(n)]
            if not open_ncrs:
                return {
                    "answer": "There are no open non-conformances for your site team right now.",
                    "citations": [],
                    "not_known": False,
                    "calculation": None,
                    "suggestions": list(SUGGESTIONS),
                }
            lines = []
            citations = []
            passages = []
            for n in open_ncrs:
                pour = pour_by_id.get(n.get("pour_id"))
                ref = pour.get("reference") if pour else None
                line = f"{n.get('reference')} ({n.get('state')}) on pour {ref or 'unknown'}: {n.get('description')} at {n.get('location')}"
                lines.append(line)
                passages.append(line)
                citations.append(_citation("non_conformance", n["id"], n.get("reference") or f"NCR-{n['id']}", "non-conformance"))
                if pour:
                    citations.append(_citation("pour", pour["id"], pour.get("reference") or "", "pour"))
            answer = f"Open non-conformances ({len(open_ncrs)}): " + "; ".join(lines) + "."
            answer = _maybe_phrase(answer, citations, passages)
            return {"answer": answer, "citations": _dedupe(citations), "not_known": False,
                    "calculation": None, "suggestions": []}

    # Awaited cylinder results
    if ("cylinder" in low or "break" in low or "test" in low) and any(
        word in low for word in ("await", "pending", "overdue", "which", "result", "still")
    ):
        awaited = [t for t in tests if records.derived_test_state(t, today) == "awaited"]
        if not awaited:
            return {
                "answer": "No cylinder results are still awaited for your site team.",
                "citations": [],
                "not_known": False,
                "calculation": None,
                "suggestions": list(SUGGESTIONS),
            }
        lines = []
        citations = []
        passages = []
        for t in awaited:
            pour = pour_by_id.get(t.get("pour_id"))
            ref = pour.get("reference") if pour else "unknown pour"
            due = records.test_due_date(t)
            overdue = records.test_overdue(t, today)
            line = (f"{ref} specimen {t.get('specimen_id')} at {t.get('break_age_days')} days, "
                    f"due {due.isoformat()}" + (" (overdue)" if overdue else ""))
            lines.append(line)
            passages.append(line)
            citations.append(_citation("cylinder_test", t["id"], ref, "cylinder test"))
            citations.append(_citation("pour", t.get("pour_id"), ref, "pour"))
        answer = f"Cylinder results still awaited ({len(awaited)}): " + "; ".join(lines) + "."
        answer = _maybe_phrase(answer, citations, passages)
        return {"answer": answer, "citations": _dedupe(citations), "not_known": False,
                "calculation": None, "suggestions": []}

    # A named pour reference anywhere in the question
    known_ref = None
    for p in pours:
        ref = (p.get("reference") or "").strip()
        if ref and ref.lower() in low:
            known_ref = p
            break

    wants_pour = any(word in low for word in ("pour", "volume", "mix grade", "mix", "temperature", "temperatures", "slab", "area", "last", "latest", "recent"))
    if wants_pour and (known_ref is not None or "pour" in low or "last" in low or "latest" in low or "temperature" in low):
        chosen = known_ref
        area_requested = None
        if chosen is None:
            # Match an area the site team really has
            matching_areas = []
            for p in pours:
                area = (p.get("area_element") or "").strip()
                if area and area.lower() in low:
                    matching_areas.append((p, area))
            if matching_areas:
                area_requested = matching_areas[0][1]
                candidates = [p for p in pours if (p.get("area_element") or "").strip().lower() == area_requested.lower()]
                candidates.sort(key=lambda p: (p.get("planned_date") or today, p["id"]))
                chosen = candidates[-1] if candidates else None
            else:
                match = re.search(r"\bin\s+(?:the\s+)?([a-z0-9][a-z0-9 \-/]{1,60})", low)
                if match:
                    area_requested = match.group(1).strip(" ?.,")
                    candidates = [p for p in pours if area_requested and area_requested in (p.get("area_element") or "").lower()]
                    if candidates:
                        candidates.sort(key=lambda p: (p.get("planned_date") or today, p["id"]))
                        chosen = candidates[-1]
                elif pours:
                    latest = sorted(pours, key=lambda p: (p.get("planned_date") or today, p["id"]))
                    chosen = latest[-1] if ("last" in low or "latest" in low or "recent" in low) else None
        if chosen is None:
            if area_requested:
                return _answer_not_known(f"There is no pour recorded for area {area_requested!r}.")
            return _answer_not_known("No matching pour is recorded for that question.")
        line = _pour_line(chosen)
        citations = [_citation("pour", chosen["id"], chosen.get("reference") or "", "pour")]
        passages = [line]
        answer = f"The record is: {line}."
        if "temperature" in low:
            readings = sc.read("temperature_readings", {"pour_id": chosen["id"]}, order="-taken_at")
            if readings:
                r_ranges = [f"{records.dec_str(r.get('concrete_temp_c'))} C concrete at {r.get('position')} on {clock.iso_site(r.get('taken_at'))}"
                            + (" [outside limits]" if r.get("flagged") else "") for r in readings[:10]]
                answer += " Temperature readings: " + "; ".join(r_ranges) + "."
                passages.append("Temperature readings: " + "; ".join(r_ranges))
                for r in readings[:10]:
                    citations.append(_citation("temperature_reading", r["id"], chosen.get("reference") or "", "temperature reading"))
            else:
                answer += " No temperature readings are recorded for it."
        answer = _maybe_phrase(answer, citations, passages)
        return {"answer": answer, "citations": _dedupe(citations), "not_known": False,
                "calculation": None, "suggestions": []}

    # List pours for the team
    if "pours" in low or ("which" in low and "pour" in low):
        if not pours:
            return _answer_not_known("No pours are recorded yet.")
        lines = [_pour_line(p) for p in pours[:20]]
        citations = [_citation("pour", p["id"], p.get("reference") or "", "pour") for p in pours[:20]]
        answer = f"Pours recorded ({len(pours)}): " + "; ".join(lines) + "."
        answer = _maybe_phrase(answer, citations, lines)
        return {"answer": answer, "citations": _dedupe(citations), "not_known": False,
                "calculation": None, "suggestions": []}

    return _answer_not_known()


def _dedupe(citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, Any]] = set()
    out = []
    for c in citations:
        key = (c.get("record_type"), c.get("record_id"))
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out
