"""Answers from the signed-in shop's rows with citations and the same money.py
arithmetic, says I do not know with allowed question kinds when no record
matches, hides personal data, and calls the chat block only to reword fetched
facts with use_rag off; without a model key it uses its own templates."""

from __future__ import annotations

import os
import re
from datetime import date, timedelta

from factory_stamped.store_blocks import run

from app import clock, db as db_mod, money

ALLOWED = (
    "which tool is where and who has it; when a hire is due back; what is late; "
    "what is owed on a hire; which tools are free for given dates; what a hire's charges come to"
)
I_DO_NOT_KNOW = "I do not know. I can answer: " + ALLOWED + "."


def _cite(kind: str, ident: str, reference: str) -> dict:
    return {"type": kind, "id": ident, "reference": reference}


def _cite_hire(database, shop_id: str, hire: dict) -> list[dict]:
    out = [_cite("hire", hire["hire_id"], hire.get("reference") or hire["hire_id"])]
    tool = db_mod.one(database, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]})
    customer = db_mod.one(database, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]})
    if tool:
        out.append(_cite("tool", tool["tool_id"], tool.get("number") or tool["tool_id"]))
    if customer:
        out.append(_cite("customer", customer["customer_id"], customer.get("name") or customer["customer_id"]))
    return out


def _cited_source(citations: list[dict]) -> str:
    parts = [f"{c['type']} {c['reference']}" for c in citations]
    return f" (source: {', '.join(parts)})" if parts else ""


def _dates_in(question: str) -> list[date]:
    today = clock.today()
    found: list[date] = []
    lowered = question.lower()
    for token in re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", question):
        try:
            found.append(date.fromisoformat(token))
        except ValueError:
            continue
    if re.search(r"\btoday\b", lowered):
        found.append(today)
    if re.search(r"\btomorrow\b", lowered):
        found.append(today + timedelta(days=1))
    if re.search(r"\byesterday\b", lowered):
        found.append(today - timedelta(days=1))
    return found


def _tool_mentions(database, shop_id: str, tools: list[dict], question: str) -> tuple[list[dict], bool]:
    """Tools of this shop named in the question; second value says a foreign tool was named."""
    lowered = question.lower()
    found: list[dict] = []
    for tool in tools:
        number = (tool.get("number") or "").strip()
        if not number:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(number.lower()) + r"(?![a-z0-9])", lowered):
            found.append(tool)
    if not found:
        for tool in tools:
            digits = re.sub(r"\D", "", tool.get("number") or "")
            if digits and digits == re.sub(r"\D", "", question):
                found.append(tool)
    if found:
        return found, False
    # A tool-like token such as T-114 or "tool 114" that is not in this shop.
    tokens = re.findall(r"(?<![a-z0-9])([a-z]{1,4}[- ]?\d{1,6})(?![a-z0-9])", lowered)
    tokens += [m for m in re.findall(r"\btool\s+(\d{1,6})\b", lowered)]
    for token in tokens:
        if re.search(r"\b(hr|bk)[-_ ]?\d+", token):
            continue
        upper = token.replace(" ", "-").upper()
        foreign = database.read("tools", {"number": upper})
        if not foreign:
            # match by digits across shops
            digits = re.sub(r"\D", "", token)
            if digits:
                foreign = [t for t in database.read("tools", {}) if re.sub(r"\D", "", t.get("number") or "") == digits]
        if foreign:
            return [], True
    return [], False


def _hire_by_reference(database, shop_id: str, question: str) -> tuple[dict | None, str | None]:
    """(hire, ref) of this shop; ref is set when a reference was named."""
    match = re.search(r"\b(HR[-_ ]?\d{1,6})\b", question, re.IGNORECASE)
    if not match:
        return None, None
    reference = match.group(1).upper().replace(" ", "-").replace("_", "-")
    if reference.upper().startswith("HR") and "-" not in reference:
        reference = reference[:2] + "-" + reference[2:]
    for hire in database.read("hires", {"shop_id": shop_id}, order="id"):
        if (hire.get("reference") or "").upper() == reference.upper():
            return hire, reference
    return None, reference


def _foreign_reference(database, pattern: str, question: str) -> bool:
    match = re.search(pattern, question, re.IGNORECASE)
    if not match:
        return False
    token = match.group(1).upper()
    if token.startswith("HR"):
        return bool(database.read("hires", {"reference": token}))
    if token.startswith("BK"):
        return bool(database.read("bookings", {"reference": token}))
    return False


def _foreign_tool_exists(database, shop_id: str, number: str) -> bool:
    for tool in database.read("tools", {"number": number}):
        if tool.get("shop_id") != shop_id:
            return True
    return False


def _charges_answer(database, shop_id: str, hire: dict) -> tuple[str, list[dict], bool]:
    snapshot = db_mod.hire_snapshot(database, shop_id, hire["hire_id"])
    if snapshot is None:
        return I_DO_NOT_KNOW, [], False
    effective, figures = snapshot["effective"], snapshot["figures"]
    citations = _cite_hire(database, shop_id, hire)
    currency = hire.get("currency") or money.currency()
    tool = db_mod.one(database, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
    text = (
        f"Hire {hire.get('reference')} (tool {tool.get('number') or hire['tool_id']}): "
        f"{figures['hire_days']} booked days at {money.fmt(effective['daily_price'])} {currency} gives hire net "
        f"{money.fmt(figures['hire_net'])}, VAT {money.fmt(figures['hire_vat'])}, total {money.fmt(figures['hire_total'])}. "
        f"Late days {figures['late_days']}, late fee net {money.fmt(figures['late_fee_net'])}, VAT "
        f"{money.fmt(figures['late_fee_vat'])}, total {money.fmt(figures['late_fee_total'])}, waived {money.fmt(figures['waived_amount'])}. "
        f"Approved damage {money.fmt(figures['damage_total'])}. Total charges {money.fmt(figures['total_charges'])} {currency}. "
        f"Deposit taken {money.fmt(effective['deposit_taken_amount'])}, refund due {money.fmt(figures['deposit_refund_due'])}, "
        f"refunded {money.fmt(figures['deposit_refunded_amount'])}, owed {money.fmt(figures['owed_amount'])}, "
        f"owed remaining {money.fmt(figures['owed_remaining'])}."
    )
    return text + _cited_source(citations), citations, True


def _free_tools(database, shop_id: str, start: date, end: date) -> list[dict]:
    from app import board, routes_bookings

    free = []
    for tool in database.read("tools", {"shop_id": shop_id}, order="id"):
        if tool.get("status") == "retired":
            continue
        if board.open_hires_for_tool(database, shop_id, tool["tool_id"]):
            continue
        if tool.get("status") == "in_repair" or routes_bookings.repair_days_overlapping(database, shop_id, tool["tool_id"], start, end):
            continue
        if routes_bookings.overlap_taken_days(database, shop_id, tool["tool_id"], start, end):
            continue
        free.append(tool)
    return free


def _reword_with_model(template: str, facts: str) -> str:
    """Use the chat block only when a model key is configured, and only for wording."""
    if not any(os.environ.get(name) for name in ("MOONSHOT_API_KEY", "KIMI_API_KEY", "CHAT_MODEL")):
        return template
    try:
        answer = run(
            "chat",
            input={
                "message": template,
                "use_rag": False,
                "system_prompt": (
                    "Reword this HireDesk counter answer in clear short sentences. Keep every figure exactly as given "
                    "and keep the source citation. Add no new fact or figure."
                ),
            },
        )
        text = answer.get("text") if isinstance(answer, dict) else None
        if not isinstance(text, str) or not text.strip():
            return template
        allowed_numbers = set(re.findall(r"\d+(?:\.\d+)?", facts))
        said_numbers = set(re.findall(r"\d+(?:\.\d+)?", text))
        if not said_numbers <= allowed_numbers:
            return template  # a figure that does not match its record is taken out
        return text.strip()
    except Exception:  # noqa: BLE001 - without a working model the template stands
        return template


def answer_question(database, shop_id: str, question: str) -> dict:
    q = (question or "").strip()
    ql = q.lower()
    if not q:
        return {"answer": I_DO_NOT_KNOW, "citations": [], "known": False}
    tools = database.read("tools", {"shop_id": shop_id}, order="id")
    hires = database.read("hires", {"shop_id": shop_id}, order="id")
    today = clock.today()

    if ("photo" in ql and ("id" in ql or "image" in ql or "picture" in ql)) or "personal data" in ql:
        return {
            "answer": "ID photos and other personal data are not shown. I can answer: " + ALLOWED + ".",
            "citations": [],
            "known": False,
        }

    hire, named_ref = _hire_by_reference(database, shop_id, q)
    if named_ref and hire is None:
        if _foreign_reference(database, r"\b(HR[-_ ]?\d{1,6})\b", q):
            return {"answer": f"Hire {named_ref} is not found in this shop.", "citations": [], "known": False}
        return {"answer": f"I do not know: no hire {named_ref} is in this shop's records. I can answer: {ALLOWED}.", "citations": [], "known": False}
    if hire is not None:
        if any(word in ql for word in ("charge", "charges", "cost", "come to", "total", "vat", "fee", "owe", "owed", "refund", "deposit", "price", "bill")):
            text, citations, known = _charges_answer(database, shop_id, hire)
            return {"answer": _reword_with_model(text, text), "citations": citations, "known": known}
        snapshot = db_mod.hire_snapshot(database, shop_id, hire["hire_id"])
        citations = _cite_hire(database, shop_id, hire)
        if snapshot is not None:
            effective, figures = snapshot["effective"], snapshot["figures"]
            text = (
                f"Hire {hire.get('reference')} is {hire.get('status')}, handed out {effective['hand_out_date']}, "
                f"due back {effective['due_date']}"
                + (f", returned {effective['return_date']}" if effective.get("return_date") else "")
                + f". Total charges {money.fmt(figures['total_charges'])}, owed {money.fmt(figures['owed_amount'])}."
            )
            return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    booking_match = re.search(r"\b(BK[-_ ]?\d{1,6})\b", q, re.IGNORECASE)
    if booking_match:
        reference = booking_match.group(1).upper().replace(" ", "-").replace("_", "-")
        for booking in database.read("bookings", {"shop_id": shop_id}, order="id"):
            if (booking.get("reference") or "").upper() == reference:
                citations = [_cite("booking", booking["booking_id"], booking.get("reference") or reference)]
                status = db_mod.booking_effective_status(booking, today)
                text = f"Booking {booking.get('reference')} is {status} for {booking['from_date']} to {booking['to_date']}."
                return {"answer": text + _cited_source(citations), "citations": citations, "known": True}
        if _foreign_reference(database, r"\b(BK[-_ ]?\d{1,6})\b", q):
            return {"answer": f"Booking {reference} is not found in this shop.", "citations": [], "known": False}
        return {"answer": f"I do not know: no booking {reference} is in this shop's records. I can answer: {ALLOWED}.", "citations": [], "known": False}

    mentioned_tools, foreign_tool = _tool_mentions(database, shop_id, tools, q)
    if foreign_tool and not mentioned_tools:
        return {"answer": "That tool is not found in this shop.", "citations": [], "known": False}

    if mentioned_tools and any(word in ql for word in ("where", "who has", "due", "due back", "out", "hire", "with", "status")):
        parts = []
        citations: list[dict] = []
        for tool in mentioned_tools:
            citations.append(_cite("tool", tool["tool_id"], tool.get("number") or tool["tool_id"]))
            open_hires = [h for h in hires if h.get("tool_id") == tool["tool_id"] and h.get("status") in ("out", "awaiting_check")]
            if open_hires:
                open_hire = open_hires[-1]
                snapshot = db_mod.hire_snapshot(database, shop_id, open_hire["hire_id"])
                customer = db_mod.one(database, "customers", {"shop_id": shop_id, "customer_id": open_hire["customer_id"]}) or {}
                due = snapshot["effective"]["due_date"] if snapshot else open_hire.get("due_date")
                citations.extend(c for c in _cite_hire(database, shop_id, open_hire) if c["type"] != "tool")
                parts.append(
                    f"Tool {tool.get('number')} is out with {customer.get('name')} on hire {open_hire.get('reference')}, due back {due}."
                )
            else:
                state = tool.get("status")
                parts.append(f"Tool {tool.get('number')} is in the shop and not out on a hire (status {state}).")
        text = " ".join(parts)
        return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    if "late" in ql:
        lines = []
        citations = []
        for hire in hires:
            if hire.get("status") in ("closed", "closed_lost"):
                continue
            snapshot = db_mod.hire_snapshot(database, shop_id, hire["hire_id"])
            if snapshot is None:
                continue
            figures = snapshot["figures"]
            if figures["late_days"] <= 0:
                continue
            tool = db_mod.one(database, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
            currency = hire.get("currency") or money.currency()
            lines.append(
                f"Hire {hire.get('reference')} (tool {tool.get('number')}) is {figures['late_days']} days late, "
                f"late fee {money.fmt(figures['late_fee_total'])} {currency} "
                f"(net {money.fmt(figures['late_fee_net'])} + VAT {money.fmt(figures['late_fee_vat'])})."
            )
            citations.extend(_cite_hire(database, shop_id, hire))
        if not lines:
            return {"answer": "No hire is late today.", "citations": [], "known": True}
        text = " ".join(lines)
        return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    if "free" in ql or "available" in ql:
        dates = _dates_in(q)
        if len(dates) >= 2:
            start, end = dates[0], dates[1]
        elif len(dates) == 1:
            start, end = dates[0], dates[0]
        else:
            return {
                "answer": "I do not know which dates you mean. Ask with two dates such as 2026-01-10 to 2026-01-12. I can answer: " + ALLOWED + ".",
                "citations": [],
                "known": False,
            }
        if start > end:
            start, end = end, start
        free = _free_tools(database, shop_id, start, end)
        citations = [_cite("tool", t["tool_id"], t.get("number") or t["tool_id"]) for t in free]
        if not free:
            return {
                "answer": f"No tools are free from {start.isoformat()} to {end.isoformat()}.",
                "citations": [],
                "known": True,
            }
        names = ", ".join(str(t.get("number")) for t in free)
        text = f"Tools free from {start.isoformat()} to {end.isoformat()}: {names}."
        return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    if "owe" in ql or "owed" in ql:
        lines = []
        citations = []
        for hire in hires:
            if hire.get("status") not in ("closed", "closed_lost"):
                continue
            snapshot = db_mod.hire_snapshot(database, shop_id, hire["hire_id"])
            if snapshot is None:
                continue
            figures = snapshot["figures"]
            if figures["owed_remaining"] <= 0:
                continue
            currency = hire.get("currency") or money.currency()
            lines.append(
                f"Hire {hire.get('reference')} owes {money.fmt(figures['owed_remaining'])} {currency} remaining "
                f"(of {money.fmt(figures['owed_amount'])} owed)."
            )
            citations.extend(_cite_hire(database, shop_id, hire))
        if not lines:
            return {"answer": "No closed hire has an amount owed remaining.", "citations": [], "known": True}
        text = " ".join(lines)
        return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    if "due back today" in ql or "returns due" in ql or ("today" in ql and ("due" in ql or "return" in ql)):
        lines = []
        citations = []
        for hire in hires:
            if hire.get("status") != "out":
                continue
            snapshot = db_mod.hire_snapshot(database, shop_id, hire["hire_id"])
            if snapshot is None or snapshot["effective"]["due_date"] != today:
                continue
            tool = db_mod.one(database, "tools", {"shop_id": shop_id, "tool_id": hire["tool_id"]}) or {}
            customer = db_mod.one(database, "customers", {"shop_id": shop_id, "customer_id": hire["customer_id"]}) or {}
            lines.append(f"Hire {hire.get('reference')} (tool {tool.get('number')}, {customer.get('name')}) is due back today, {today.isoformat()}.")
            citations.extend(_cite_hire(database, shop_id, hire))
        if not lines:
            return {"answer": "No hire is due back today.", "citations": [], "known": True}
        text = " ".join(lines)
        return {"answer": _reword_with_model(text, text) + _cited_source(citations), "citations": citations, "known": True}

    return {"answer": I_DO_NOT_KNOW, "citations": [], "known": False}
