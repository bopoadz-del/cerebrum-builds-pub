"""Plain-language manager questions answered from this tenant's own records with cited sources."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app import schema
from app.errors import ApiError, as_decimal, text_value
from app.money import business_today, current_period, half_up, parse_period, require_currency, require_tax_rate
from app.audit_helpers import log_event
from app.adapters import budget_compare_adapter, chat_adapter, cover_adapter, database_adapter as db, stock_adapter, vector_adapter
from app.services import owner_scope


ASKABLE = (
    "which buildings are over budget for a period; how many work orders are open at a building and for how long; "
    "which contractor insurance or licence runs out this month or within N days; which spare parts are low in stock; "
    "invoice and VAT totals; counts of buildings, contractors and work orders; and built-in trade arithmetic such as "
    "VAT at the platform rate, percentages, areas and volumes from values you give"
)


def _source(resource_type: str, resource_id: Any, label: str, *, period: str | None = None, detail: Any = None) -> dict[str, Any]:
    out = {"resource_type": resource_type, "resource_id": str(resource_id), "label": label}
    if period is not None:
        out["period"] = period
    if detail is not None:
        out["detail"] = detail
    return out


def _period_from_question(q: str) -> str | None:
    m = re.search(r"\b(20\d{2})[-/](0[1-9]|1[0-2])\b", q)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return None


def _find_building(conn, tenant_id: str, q: str) -> dict[str, Any] | None:
    ql = q.casefold()
    rows = db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant_id)))
    for row in rows:
        if (row["code"] or "").casefold() in ql and len(row["code"]) >= 2:
            return row
    for row in rows:
        name = (row["name"] or "").casefold()
        if len(name) >= 3 and name in ql:
            return row
    return None


def _arithmetic(q: str) -> dict[str, Any] | None:
    ql = q.casefold()
    # VAT on an amount given by the user
    if "vat" in ql or "tax" in ql:
        amount = None
        after_prep = re.search(r"(?:on|of|for)\s*(?:aed|dirhams?)?\s*(\d+(?:\.\d{1,2})?)", ql)
        if after_prep:
            try:
                amount = Decimal(after_prep.group(1))
            except Exception:  # noqa: BLE001
                amount = None
        if amount is None:
            matches = re.findall(r"(?<![\w-])(\d+(?:\.\d{1,2})?)", q)
            for raw in matches:
                if ("%" in q) and (raw + "%" in q or "%" in q[max(0, q.find(raw) - 2): q.find(raw) + len(raw) + 2]):
                    continue
                try:
                    candidate = Decimal(raw)
                except Exception:  # noqa: BLE001
                    continue
                if candidate >= 100:
                    amount = candidate
                    break
        if amount is not None:
            rate = require_tax_rate()
            vat = half_up(amount * rate, 2)
            total = half_up(amount + vat, 2)
            return {
                "answer": (
                    f"At the platform VAT rate of {float(rate) * 100:g}% on {amount:.2f}, VAT is {vat:.2f} "
                    f"and the total is {total:.2f}. This is built-in trade arithmetic from the VAT rate setting."
                ),
                "sources": [_source("built_in_trade_formula", "vat", "VAT = amount x PLATFORM_TAX_RATE", detail={"amount": float(amount), "rate": float(rate)})],
            }
    # percentage of an amount
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)", ql)
    if m:
        pct = Decimal(m.group(1))
        base = Decimal(m.group(2))
        result = half_up(base * pct / Decimal("100"), 2)
        return {
            "answer": f"{pct:g}% of {base:g} is {result:g}.",
            "sources": [_source("built_in_trade_formula", "percentage", "amount x percent / 100")],
        }
    # area or volume from dimensions
    if any(word in ql for word in ("area", "volume", "square", "cubic", "metre", "meter", "floor")):
        dims = re.findall(r"(\d+(?:\.\d+)?)", q)
        m2 = re.search(r"(\d+(?:\.\d+)?)\s*(?:m|metres?|meters?)?\s*(?:by|x|\*)\s*(\d+(?:\.\d+)?)(?:\s*(?:m|metres?|meters?)?\s*(?:by|x|\*)\s*(\d+(?:\.\d+)?))?", ql)
        if m2:
            a = Decimal(m2.group(1)); b = Decimal(m2.group(2))
            if m2.group(3) and "volume" in ql:
                c = Decimal(m2.group(3))
                vol = (a * b * c).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                return {
                    "answer": f"The volume of {a:g} x {b:g} x {c:g} is {vol:g} cubic units.",
                    "sources": [_source("built_in_trade_formula", "volume", "length x width x height")],
                }
            area = (a * b).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return {
                "answer": f"The area of {a:g} x {b:g} is {area:g} square units.",
                "sources": [_source("built_in_trade_formula", "area", "length x width")],
            }
    return None


def _unknown(searched_by: list[str]) -> dict[str, Any]:
    return {
        "answer": "I do not know. The product's records do not hold the answer to that question, and I will not give the nearest thing in its place. I can answer about: " + ASKABLE + ".",
        "sources": [],
        "model": "deterministic",
        "searched_by": searched_by,
    }


def ask(user: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    tenant = user["tenant_id"]
    question = text_value(data, "question")
    if not question:
        raise ApiError(422, "question is required", field="question")
    ql = question.casefold()
    searched_by = ["structured_records", "vector_search"]
    qa_id = db.new_id("qa")
    model = "deterministic"
    with db.connect() as conn:
        hits = vector_adapter.search(conn, tenant, question, owner_id=user.get("owner_id") if user.get("role") == "owner" else None)
        # 1. Built-in trade arithmetic (does not read uploaded workbooks)
        arithmetic = _arithmetic(question)
        if arithmetic:
            answer = arithmetic["answer"]
            sources = arithmetic["sources"]
            result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": ["built_in_formulas"], "message": "Built-in trade arithmetic from values you gave."}
        elif "over budget" in ql or ("budget" in ql and "over" in ql):
            period = _period_from_question(question) or current_period()
            parse_period(period)
            cmp = budget_compare_adapter.compare(conn, tenant, period)
            over_lines = [l for l in cmp["lines"] if l["over_budget"]]
            if not cmp["lines"] and not cmp["unallocated"] and cmp["actual_total"] == 0 and cmp["budget_total"] == 0:
                result = _unknown(searched_by)
            else:
                buildings = sorted({l["building_code"] for l in over_lines})
                sources = [
                    _source("budget", f"{l['building_code']}:{l['cost_code']}:{l['currency']}", f"{l['building_code']} {l['cost_code']}", period=period, detail={"budget": l["budget_total"], "actual": l["actual_total"], "variance": l["variance"]})
                    for l in over_lines
                ]
                if not sources:
                    sources = [_source("budget", period, f"Budget and actual figures for {period}", period=period, detail={"budget_total": cmp["budget_total"], "actual_total": cmp["actual_total"]})]
                if over_lines:
                    parts = []
                    for b in buildings:
                        b_lines = [l for l in over_lines if l["building_code"] == b]
                        b_budget = sum(Decimal(str(l["budget_total"])) for l in b_lines)
                        b_actual = sum(Decimal(str(l["actual_total"])) for l in b_lines)
                        pct = ((b_actual - b_budget) / b_budget * Decimal("100")) if b_budget > 0 else Decimal("100")
                        parts.append(f"{b} (budget {b_budget:.2f}, actual {b_actual:.2f}, {pct:.2f}% over)")
                    answer = f"Buildings over budget for {period}: " + "; ".join(parts) + "."
                else:
                    answer = f"No building is over budget for period {period}: budget {cmp['budget_total']:.2f}, actual {cmp['actual_total']:.2f}."
                result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's budget and cost records."}
        elif any(word in ql for word in ("insurance", "licence", "license", "cover", "policy")) and any(word in ql for word in ("expire", "expiring", "runs out", "run out", "this month", "renew")):
            today = business_today()
            covers_all = cover_adapter.list_covers(conn, tenant)
            if not covers_all:
                result = _unknown(searched_by)
            else:
                sources = []
                matched = []
                within_match = re.search(r"within\s+(\d+)\s+days?", ql)
                if within_match:
                    days = int(within_match.group(1))
                    rows = cover_adapter.running_out(conn, tenant, today, days, None)
                    for c in rows:
                        status = cover_adapter.cover_status(c, today)
                        if status not in ("withdrawn", "expired"):
                            matched.append((c, status))
                elif "this month" in ql:
                    month_prefix = today.strftime("%Y-%m")
                    for c in covers_all:
                        status = cover_adapter.cover_status(c, today)
                        if status in ("withdrawn",):
                            continue
                        if str(c["valid_to"]).startswith(month_prefix) and str(c["valid_to"]) >= today.isoformat():
                            matched.append((c, status))
                else:
                    rows = cover_adapter.running_out(conn, tenant, today, 30, None)
                    for c in rows:
                        status = cover_adapter.cover_status(c, today)
                        if status not in ("withdrawn", "expired"):
                            matched.append((c, status))
                names = {c["id"]: c["name"] for c in db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant)))}
                if matched:
                    parts = []
                    for c, status in matched:
                        cname = names.get(c["contractor_id"], c["contractor_id"])
                        parts.append(f"{cname}: {c['kind']} ({c['number']}) valid to {c['valid_to']} [{status}]")
                        sources.append(_source("contractor_cover", c["id"], f"{cname} {c['kind']}", period=str(c["valid_to"]), detail={"contractor": cname, "kind": c["kind"], "valid_to": c["valid_to"], "status": status}))
                    answer = "Contractor covers running out: " + "; ".join(parts) + "."
                else:
                    answer = "No contractor cover runs out in the period the question asks about; covers held in the records: " + "; ".join(f"{c['kind']} {c['number']} valid to {c['valid_to']}" for c in covers_all[:10]) + "."
                    sources = [_source("contractor_cover", c["id"], c["kind"], period=str(c["valid_to"])) for c in covers_all[:10]]
                result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's contractor cover records."}
        elif any(word in ql for word in ("low stock", "running low", "reorder", "safety stock", "out of stock")) or ("stock" in ql and any(w in ql for w in ("low", "below", "short"))):
            pos = stock_adapter.position(conn, tenant)
            if not pos["rows"]:
                result = _unknown(searched_by)
            else:
                low = pos["low_stock"]
                if low:
                    parts = []
                    sources = []
                    for row in low:
                        parts.append(f"{row.get('part_name')} ({row.get('part_code')}) at {row.get('store_name')}: on hand {row.get('on_hand')}, reorder point {row.get('reorder_point')}, safety stock {row.get('safety_stock')}")
                        sources.append(_source("stock", row["id"], f"{row.get('part_name')} at {row.get('store_name')}", detail={"on_hand": row.get("on_hand"), "reorder_point": row.get("reorder_point")}))
                    answer = "Spare parts at or below their low-stock levels: " + "; ".join(parts) + "."
                else:
                    answer = "No spare part is at or below its reorder point or safety stock."
                    sources = [_source("stock", r["id"], f"{r.get('part_name')} at {r.get('store_name')}", detail={"on_hand": r.get("on_hand")}) for r in pos["rows"][:10]]
                result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's stock records."}
        elif ("open" in ql or "still open" in ql) and ("work order" in ql or "work orders" in ql or "orders" in ql):
            building = _find_building(conn, tenant, question)
            wos = owner_scope.visible_work_orders(conn, tenant, user)
            if building:
                wos = [w for w in wos if w["building_id"] == building["id"]]
            if not wos:
                if building:
                    result = {"answer": f"There are no open work orders at {building['name']} ({building['code']}).", "sources": [_source("building", building["id"], f"{building['code']} {building['name']}")], "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's work-order records."}
                else:
                    result = _unknown(searched_by)
            else:
                open_ones = [w for w in wos if w["status"] not in ("closed", "cancelled")]
                today = business_today()
                if open_ones:
                    parts = []
                    sources = []
                    for w in open_ones:
                        try:
                            days = (today - date.fromisoformat(str(w["reported_on"]))).days
                        except Exception:  # noqa: BLE001
                            days = 0
                        parts.append(f"{w['work_order_no']} ({w['title']}) status {w['status']}, reported {w['reported_on']}, {days} day(s) open")
                        sources.append(_source("work_order", w["id"], f"{w['work_order_no']} {w['title']}", period=str(w["reported_on"]), detail={"status": w["status"], "reported_on": w["reported_on"], "days_open": days}))
                    where = f" at {building['name']} ({building['code']})" if building else ""
                    answer = f"There are {len(open_ones)} work order(s) still open{where}: " + "; ".join(parts) + "."
                else:
                    where = f" at {building['name']} ({building['code']})" if building else ""
                    answer = f"There are no work orders still open{where}."
                    sources = [_source("work_order", w["id"], w["work_order_no"], period=str(w["reported_on"])) for w in wos[:10]]
                result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's work-order records."}
        elif "how many" in ql and any(word in ql for word in ("building", "buildings", "contractor", "contractors", "owner", "owners", "work order", "work orders")):
            sources = []
            bits = []
            if "building" in ql:
                rows = db.rows(conn.execute(schema.buildings.select().where(schema.buildings.c.tenant_id == tenant)))
                bits.append(f"{len(rows)} building(s)")
                sources += [_source("building", r["id"], f"{r['code']} {r['name']}") for r in rows[:20]]
            if "contractor" in ql:
                rows = db.rows(conn.execute(schema.contractors.select().where(schema.contractors.c.tenant_id == tenant)))
                bits.append(f"{len(rows)} contractor(s)")
                sources += [_source("contractor", r["id"], r["name"]) for r in rows[:20]]
            if "owner" in ql:
                rows = db.rows(conn.execute(schema.owners.select().where(schema.owners.c.tenant_id == tenant)))
                bits.append(f"{len(rows)} owner company(ies)")
                sources += [_source("owner", r["id"], r["name"]) for r in rows[:20]]
            if "work order" in ql or "work orders" in ql:
                rows = owner_scope.visible_work_orders(conn, tenant, user)
                bits.append(f"{len(rows)} work order(s)")
                sources += [_source("work_order", r["id"], r["work_order_no"], period=str(r["reported_on"])) for r in rows[:20]]
            if bits:
                result = {"answer": "The records hold " + ", ".join(bits) + ".", "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's register records."}
            else:
                result = _unknown(searched_by)
        elif any(word in ql for word in ("invoice", "invoiced", "owed", "outstanding")):
            invoices = owner_scope.visible_invoices(conn, tenant, user)
            if not invoices:
                result = _unknown(searched_by)
            else:
                currency = require_currency()
                relevant = [i for i in invoices if i["currency"] == currency]
                subtotal = sum((Decimal(i["subtotal"]) for i in relevant), Decimal("0"))
                vat = sum((Decimal(i["vat"]) for i in relevant), Decimal("0"))
                total = sum((Decimal(i["total"]) for i in relevant), Decimal("0"))
                answer = (
                    f"For {currency} invoices held in the records: subtotal {subtotal:.2f}, VAT held apart {vat:.2f}, total {total:.2f} "
                    f"across {len(relevant)} invoice(s). Recorded only: the product does not move money."
                )
                sources = [_source("invoice", i["id"], i["invoice_no"], period=f"{i['period_start']}..{i['period_end']}", detail={"status": i["status"], "vat": i["vat"], "total": i["total"]}) for i in relevant[:20]]
                result = {"answer": answer, "sources": sources, "model": "deterministic", "searched_by": searched_by, "message": "Answer built from this customer's invoice records."}
        else:
            result = _unknown(searched_by)
    # Optional model chat; a model failure falls back to the deterministic record answer.
    if chat_adapter.configured():
        chat_result = chat_adapter.ask(question, result["sources"], result["answer"])
        if chat_result.get("answer"):
            result["answer"] = chat_result["answer"]
        if chat_result.get("model"):
            result["model"] = chat_result["model"]
    else:
        result["model"] = "deterministic"
    log_event(
        tenant, user["id"], "qa.ask", "qa", qa_id,
        after={"question": question, "answer": result["answer"][:400], "sources": result["sources"][:10], "model": result.get("model")},
        category="query",
    )
    return {
        "answer": result["answer"],
        "sources": result["sources"],
        "model": result.get("model") or "deterministic",
        "searched_by": result.get("searched_by") or searched_by,
        "message": result.get("message") or "Answer built from this customer's own records with sources cited.",
    }
