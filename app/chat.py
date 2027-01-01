"""The shop assistant: answers worked out by rule from the caller's own shop's records, with its citations.

When the records hold no answer the product says it does not know and names what can be asked. The model, when a key
is set, only rewords the sentence the rules built: the rows, the figures and the citations are the product's own.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Header

from . import booking_rules, clock, money, settings, store, validators
from .errors import NotFound

router = APIRouter()

SUGGESTIONS = [
    "Where is tool HD-001 and who has it?",
    "Who has tool HD-001 and until when?",
    "What is late today?",
    "Which tools are free from 2027-01-05 to 2027-01-07?",
]

DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _citations(items: list[dict]) -> list[dict]:
    return items


def _answer_tool(shop_id: str, tool: dict, database) -> dict:
    number = tool["number"]
    citations = [{"type": "tool", "id": tool["tool_id"], "label": f"tool {number}"}]
    state = tool["state"]
    if state == "on_hire":
        open_rows = [b for b in database.read("bookings", {"shop_id": shop_id, "tool_id": tool["tool_id"]})
                     if b["state"] == "handed_out"]
        if open_rows:
            booking = open_rows[-1]
            customer = database.read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
            name = customer[0]["name"] if customer else booking["customer_id"]
            citations.append({"type": "booking", "id": booking["booking_id"],
                              "label": f"booking {booking['booking_id']} for tool {number}"})
            citations.append({"type": "customer", "id": booking["customer_id"], "label": f"customer {name}"})
            late_days = max(0, (clock.today() - booking["to_date"]).days)
            tail = f" It is {late_days} day(s) late." if late_days > 0 else ""
            return {
                "answer": f"Tool {number} is on hire: {name} has it and it is booked to be back by {booking['to_date'].isoformat()}.{tail}",
                "known": True, "citations": citations,
            }
    if state == "in_repair":
        repairs = database.read("repairs", {"shop_id": shop_id, "tool_id": tool["tool_id"], "state": "open"}, limit=1)
        reason = repairs[0]["reason"] if repairs else "no reason recorded"
        if repairs:
            citations.append({"type": "repair", "id": repairs[0]["repair_id"], "label": f"repair {repairs[0]['repair_id']}"})
        return {"answer": f"Tool {number} is in repair since {repairs[0]['started_on'].isoformat() if repairs else 'now'}: {reason}.",
                "known": True, "citations": citations}
    if state == "booked":
        pass
    next_rows = [b for b in database.read("bookings", {"shop_id": shop_id, "tool_id": tool["tool_id"]})
                 if b["state"] == "booked" and b["to_date"] >= clock.today()]
    if next_rows:
        booking = sorted(next_rows, key=lambda b: b["from_date"])[0]
        customer = database.read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
        name = customer[0]["name"] if customer else booking["customer_id"]
        citations.append({"type": "booking", "id": booking["booking_id"],
                          "label": f"booking {booking['booking_id']} for tool {number}"})
        citations.append({"type": "customer", "id": booking["customer_id"], "label": f"customer {name}"})
        return {
            "answer": f"Tool {number} is in the shop ({state}) and booked to {name} from {booking['from_date'].isoformat()} "
                      f"to {booking['to_date'].isoformat()}.",
            "known": True, "citations": citations,
        }
    return {"answer": f"Tool {number} is in the shop ({state}) and is not booked for any coming day.",
            "known": True, "citations": citations}


def _answer_late(shop_id: str, database) -> dict:
    today = clock.today()
    bookings = [b for b in database.read("bookings", {"shop_id": shop_id})
                if b["state"] == "handed_out" and b["to_date"] < today]
    if not bookings:
        return {"answer": "Nothing is late today: no tool that is out on hire is past its booked to date.",
                "known": True, "citations": []}
    parts, citations = [], []
    for booking in bookings:
        customer = database.read("customers", {"shop_id": shop_id, "customer_id": booking["customer_id"]}, limit=1)
        tool = database.read("tools", {"shop_id": shop_id, "tool_id": booking["tool_id"]}, limit=1)
        name = customer[0]["name"] if customer else booking["customer_id"]
        number = tool[0]["number"] if tool else booking["tool_id"]
        days = (today - booking["to_date"]).days
        parts.append(f"tool {number} is with {name}, booked to {booking['to_date'].isoformat()}, {days} day(s) late")
        citations.append({"type": "booking", "id": booking["booking_id"], "label": f"booking {booking['booking_id']}"})
        citations.append({"type": "tool", "id": booking["tool_id"], "label": f"tool {number}"})
        citations.append({"type": "customer", "id": booking["customer_id"], "label": f"customer {name}"})
    return {"answer": "Late today: " + "; ".join(parts) + ".", "known": True, "citations": citations}


def _answer_free(shop_id: str, from_date, to_date, database) -> dict:
    from . import booking_rules as rules
    tools = rules.free_tools(shop_id, from_date, to_date)
    if not tools:
        return {"answer": f"No tool is free on every day from {from_date.isoformat()} to {to_date.isoformat()}.",
                "known": True, "citations": []}
    parts = [f"{t['number']} at {t['daily_price']} a day" for t in tools]
    citations = [{"type": "tool", "id": t["tool_id"], "label": f"tool {t['number']}"} for t in tools]
    return {"answer": f"Free from {from_date.isoformat()} to {to_date.isoformat()}: " + "; ".join(parts) + ".",
            "known": True, "citations": citations}


def answer_question(shop_id: str, question: str) -> dict:
    database = store.get()
    text = question.strip()
    lowered = text.lower()
    tools = database.read("tools", {"shop_id": shop_id})
    mentioned = [tool for tool in tools if tool["number"].lower() in lowered]
    dates = DATE_RE.findall(text)
    if ("free" in lowered or "available" in lowered) and len(dates) >= 2:
        start = clock.parse_day(dates[0], "question")
        end = clock.parse_day(dates[1], "question")
        if end < start:
            return {"answer": "I do not know which range you mean: the second date is before the first. "
                              "Ask with two dates, the later one second.", "known": False, "citations": [], "suggestions": SUGGESTIONS}
        result = _answer_free(shop_id, start, end, database)
    elif "free" in lowered or "available" in lowered:
        return {"answer": "I do not know which days you mean. Ask with two dates, such as: "
                          "Which tools are free from 2027-01-05 to 2027-01-07?", "known": False, "citations": [],
                "suggestions": SUGGESTIONS}
    elif "late" in lowered or "overdue" in lowered:
        result = _answer_late(shop_id, database)
    elif mentioned:
        result = _answer_tool(shop_id, mentioned[0], database)
    elif any(word in lowered for word in ("where is", "who has", "when is", "booked", "until")):
        result = {"answer": "I do not know which tool you mean. Name the tool number in your question, such as: "
                            "Where is tool HD-001 and who has it?",
                  "known": False, "citations": [], "suggestions": SUGGESTIONS}
    else:
        result = {"answer": "I do not know. I answer from this shop's records for: where a tool is, who has it and until "
                            "when, which tools are free for some days, and what is late.",
                  "known": False, "citations": [], "suggestions": SUGGESTIONS}
    result.setdefault("suggestions", [])
    return result


def reword(question: str, built: dict) -> str:
    """The model only rewords the sentence the rules built, when a key is set. A failure keeps the rule wording."""
    if not settings.chat_api_key():
        return built["answer"]
    try:
        from factory_stamped.store_blocks import run as block_run
        got = block_run("chat", input={
            "message": ("Rewrite this answer in one short clear sentence. Keep every figure, tool number, name and date "
                        f"exactly as it is.\nQuestion: {question}\nAnswer: {built['answer']}"),
            "use_rag": False, "max_tokens": 180,
        })
        text = (got or {}).get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
    except Exception:  # noqa: BLE001 - the rule-built answer stands
        pass
    return built["answer"]


@router.post("/api/chat")
async def post_chat(body: dict | None = None, authorization: str | None = Header(default=None)):
    from . import deps
    caller = deps.caller_from_header(authorization)
    caller.require("chat.use")
    data = validators.as_object(body)
    question = validators.req_text(data, "question", max_len=1000)
    built = answer_question(caller.shop_id, question)
    answer = reword(question, built)
    return {
        "answer": answer,
        "known": bool(built["known"]),
        "citations": built.get("citations") or [],
        "suggestions": built.get("suggestions") or [],
    }
