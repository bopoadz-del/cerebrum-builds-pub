"""Deterministic in-product answers over Handy's own records and built-in formulas.

Answers a signed-in user's question from the product's own jobs, bids, holds,
ledger lines and certificates, citing the record ids and ledger entries each
figure came from.  The general formulas (platform fee, VAT on the whole job
price, contractor net) are computed in code; no outside system, no LLM and no
uploaded documents are used.
"""

from __future__ import annotations

import re
from decimal import Decimal

from fastapi import APIRouter, Request

from . import db, money, rbac, security
from .adapters import payment_escrow_adapter as escrow_adapter
from .adapters import readiness_engine_adapter as readiness_adapter
from .adapters import vector_search_adapter as vector_adapter
from .models import TRADE_CATEGORIES, read_json_object, require_fields, require_text

router = APIRouter()

TRADE_KEYWORDS = {
    "plumbing": ("plumb",),
    "delivery_driving": ("delivery", "driving", "driver", "courier"),
    "painting": ("paint",),
    "carpentry": ("carpen", "carpenter", "wood"),
}


def _detect_trade(question: str) -> str | None:
    q = question.lower()
    for trade, words in TRADE_KEYWORDS.items():
        if any(word in q for word in words):
            return trade
    return None


def _extract_amount(question: str):
    """Pull an explicit AED amount out of the question for formula answers."""
    text = question.replace(",", "")
    patterns = [
        r"aed\s*([0-9]+(?:\.[0-9]{1,2})?)",
        r"([0-9]+(?:\.[0-9]{1,2})?)\s*(?:aed|dirhams?|dh)\b",
        r"(?:for|price of|amount of|job price of|cost of)\s+([0-9]+(?:\.[0-9]{1,2})?)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            try:
                return money.parse_money(match.group(1), "amount_aed", positive=True)
            except money.MoneyError:
                return None
    return None


def _cite(citations: list, kind: str, record_id: str, detail: str = "") -> None:
    if not record_id:
        return
    if any(c["id"] == record_id for c in citations):
        return
    citations.append({"type": kind, "kind": kind, "id": record_id, "record_id": record_id,
                      "detail": detail})


def _money(value) -> str:
    return f"{Decimal(str(value)):.2f}"


def _figures_for_job(conn, job) -> tuple[dict, str]:
    totals = escrow_adapter.job_totals(conn, job)
    if totals is not None:
        return {
            "source": f"payment hold {totals['hold_id']}",
            "job_id": job["job_id"],
            "base_price_aed": float(totals["agreed_price_aed"]),
            "platform_fee_aed": float(totals["fee_aed"]),
            "vat_aed": float(totals["vat_aed"]),
            "contractor_net_aed": float(totals["contractor_net_aed"]),
            "hold_total_aed": float(totals["hold_total_aed"]),
            "tax_inclusive": totals["tax_inclusive"],
        }, "hold"
    quote = money.quote(Decimal(str(job["budget_aed"])), bool(job["tax_inclusive"]))
    return {
        "source": f"budget of job {job['job_id']} (job is {job['status']}, not yet awarded)",
        "job_id": job["job_id"],
        "base_price_aed": float(quote["agreed_price_aed"]),
        "platform_fee_aed": float(quote["fee_aed"]),
        "vat_aed": float(quote["vat_aed"]),
        "contractor_net_aed": float(quote["contractor_net_aed"]),
        "hold_total_aed": float(quote["hold_total_aed"]),
        "tax_inclusive": quote["tax_inclusive"],
    }, "budget"


def _job_citations(conn, job, citations: list) -> None:
    _cite(citations, "job", job["job_id"],
          f"{job['trade_category']} job in {job['status']} at {job['location_text']}")
    hold = escrow_adapter.get_hold(conn, job["job_id"])
    if hold:
        _cite(citations, "hold", hold["hold_id"],
              f"frozen hold: agreed {hold['agreed_price_aed']}, fee {hold['fee_aed']}, "
              f"VAT {hold['vat_aed']}, net {hold['contractor_net_aed']}")
    for line in conn.execute(
        "SELECT entry_id, entry_type, amount_aed FROM ledger WHERE job_id=? ORDER BY created_at ASC",
        (job["job_id"],),
    ).fetchall():
        _cite(citations, "ledger", line["entry_id"],
              f"{line['entry_type']} {line['amount_aed']} AED")


def _pick_job(conn, user, jobs: list, question: str, trade: str | None,
              prefer_hold: bool, prefer_bids: bool):
    q = question.lower()
    match = re.search(r"job_[0-9a-f]{6,}", q)
    if match:
        for job in jobs:
            if job["job_id"] == match.group(0):
                return job
    if not jobs:
        return None
    customer_profile = security.party_id(user, "customer")
    contractor_profile = security.party_id(user, "contractor")
    scored = []
    for job in jobs:
        score = 0.0
        if trade and job["trade_category"] == trade:
            score += 5.0
        elif trade:
            score -= 2.0
        if customer_profile and job["customer_profile_id"] == customer_profile:
            score += 1.0
        if contractor_profile and job["awarded_contractor_profile_id"] == contractor_profile:
            score += 1.0
        if "my" in q or "mine" in q:
            if (customer_profile and job["customer_profile_id"] == customer_profile) or (
                contractor_profile and job["awarded_contractor_profile_id"] == contractor_profile
            ):
                score += 1.5
        if prefer_hold and escrow_adapter.get_hold(conn, job["job_id"]):
            score += 2.0
        if prefer_bids:
            if conn.execute("SELECT 1 FROM bids WHERE job_id=? LIMIT 1", (job["job_id"],)).fetchone():
                score += 2.0
        if job["status"] != "cancelled":
            score += 0.1
        scored.append((score, job["created_at"], job))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return scored[0][2]


@router.post("/v1/answers")
async def answer_question(request: Request):
    user = security.current_user(request)
    data = await read_json_object(request)
    require_fields(data, ["question"])
    question = require_text(data, "question", max_len=1000)

    # Rates and currency are always read from the deploy settings in code.
    fee_rate = money.platform_fee_rate()
    vat_rate = money.tax_rate()
    currency_code = money.currency()
    country_code = money.country()
    formula = {
        "platform_fee_rate": float(fee_rate),
        "vat_rate": float(vat_rate),
        "platform_fee_formula": "platform fee = job price x platform_fee_rate",
        "vat_formula": "VAT = whole job price x vat_rate (not the platform fee; on the inclusive price when tax_inclusive)",
        "contractor_net_formula": "contractor net = job price - platform fee (less VAT when the price is tax-inclusive)",
        "vat_base": "whole job price",
        "currency": currency_code,
        "country": country_code,
        "rounding": money.ROUNDING_RULE,
    }

    lower = question.lower()
    cert_intent = any(w in lower for w in ("certificate", "certificates", "certified", "licence",
                                           "license", "certification"))
    hold_intent = any(w in lower for w in ("hold", "held", "escrow", "payment", "cover", "covers",
                                           "covered"))
    bid_intent = any(w in lower for w in ("bid", "bids", "offer", "offers", "bidding"))
    formula_intent = any(w in lower for w in ("fee", "vat", "net", "commission", "formula", "charge"))
    state_intent = any(w in lower for w in ("state", "status", "progress", "what happened", "done",
                                            "where is"))
    trade = _detect_trade(lower)
    explicit_amount_pre = _extract_amount(question)
    use_explicit = (
        explicit_amount_pre is not None
        and "my" not in lower and "mine" not in lower
        and not re.search(r"job_[0-9a-f]{6,}", lower)
        and not any(w in lower for w in ("state", "status", "progress", "what happened"))
    )
    citations: list[dict] = []

    with db.transaction() as conn:
        jobs = rbac.visible_jobs(conn, user)
        bids = rbac.visible_bids(conn, user)
        certificates = rbac.visible_certificates(conn, user)
        invoices = rbac.visible_invoices(conn, user)

        # Retrieval over the product's own records (only records visible to the caller).
        visible_ids = set()
        visible_ids.update(j["job_id"] for j in jobs)
        visible_ids.update(b["bid_id"] for b in bids)
        visible_ids.update(c["certificate_id"] for c in certificates)
        visible_ids.update(i["invoice_id"] for i in invoices)
        for job in jobs:
            hold = escrow_adapter.get_hold(conn, job["job_id"])
            if hold:
                visible_ids.add(hold["hold_id"])
            for line in conn.execute("SELECT entry_id FROM ledger WHERE job_id=?", (job["job_id"],)).fetchall():
                visible_ids.add(line["entry_id"])
        collection = vector_adapter.build_collection(conn, keep_ids=visible_ids)
        retrieved = collection.search(question, k=6)

        contractor_profile = security.party_id(user, "contractor")
        customer_profile = security.party_id(user, "customer")

        # ---- certificates ----
        if cert_intent or ("missing" in lower and ("certificate" in lower or trade)):
            catalogue = readiness_adapter.catalogue()
            if trade:
                required = readiness_adapter.required_for(trade)
                if contractor_profile:
                    own = [c for c in certificates if c["contractor_profile_id"] == contractor_profile]
                    result = readiness_adapter.evaluate_certificates(own, trade)
                    for c in own:
                        if c["trade_category"] == trade:
                            _cite(citations, "certificate", c["certificate_id"],
                                  f"{c['certificate_type']} number {c['certificate_number']} is {c['status']}"
                                  f" (expires {c['expires_on']})")
                    if not any(c["trade_category"] == trade for c in own):
                        _cite(citations, "certificate_catalogue", f"catalogue:{trade}",
                              f"required certificates for {trade}: {', '.join(required)}")
                    if result["passed"]:
                        answer = (f"For {trade}, the required certificate(s) are {', '.join(required)}. "
                                  f"Your certificate set for {trade} is fully approved and unexpired. "
                                  f"Sources: " + ", ".join(c["id"] for c in citations))
                    else:
                        answer = (f"For {trade}, the required certificate(s) are {', '.join(required)}. "
                                  f"Still missing or not approved for you: " + "; ".join(result["unmet"]) + ". "
                                  f"Sources: " + ", ".join(c["id"] for c in citations))
                else:
                    _cite(citations, "certificate_catalogue", f"catalogue:{trade}",
                          f"required certificates for {trade}: {', '.join(required)}")
                    answer = (f"For {trade}, the required certificate(s) are {', '.join(required)}. "
                              f"A contractor must have every one approved by a platform admin before being "
                              f"awarded a {trade} job. Sources: " + ", ".join(c["id"] for c in citations))
            else:
                parts = []
                for t in TRADE_CATEGORIES:
                    req = ", ".join(catalogue[t])
                    _cite(citations, "certificate_catalogue", f"catalogue:{t}",
                          f"required certificates for {t}: {req}")
                    parts.append(f"{t}: {req}")
                answer = "Required certificates by trade - " + "; ".join(parts) + ". " \
                         "A contractor must have every required certificate approved before being awarded a job."
            _cite_formula_citations(formula, citations, retrieved)
            return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}

        # Choose the job most relevant to the question.
        job = _pick_job(conn, user, jobs, question, trade,
                        prefer_hold=(hold_intent or formula_intent),
                        prefer_bids=bid_intent)

        # ---- payment hold ----
        if hold_intent and not bid_intent:
            if job is None:
                answer = "No job is visible to your account, so there is no payment hold to describe."
            else:
                totals = escrow_adapter.job_totals(conn, job)
                _job_citations(conn, job, citations)
                if totals is None:
                    answer = (f"Job {job['job_id']} ({job['trade_category']}) is {job['status']} and has no "
                              f"payment hold yet; a hold is created when the customer awards a bid. "
                              f"Source: {job['job_id']}.")
                else:
                    if escrow_adapter.has_release(conn, job["job_id"]):
                        hold_status = "released to the contractor, platform and government"
                    elif escrow_adapter.has_refund(conn, job["job_id"]):
                        hold_status = "refunded to the customer"
                    else:
                        hold_status = "held"
                    tax_note = ("the price is tax-inclusive, so VAT is the portion inside the price"
                                if totals["tax_inclusive"] else
                                "VAT is charged on the whole job price on top of it")
                    answer = (
                        f"Payment hold {totals['hold_id']} for job {job['job_id']} covers "
                        f"AED {_money(totals['hold_total_aed'])} ({hold_status}). It breaks down as: "
                        f"agreed job price AED {_money(totals['agreed_price_aed'])}, platform fee "
                        f"AED {_money(totals['fee_aed'])} ({float(fee_rate) * 100:.2f}% of the job price), "
                        f"VAT AED {_money(totals['vat_aed'])} ({float(vat_rate) * 100:.2f}% on the whole job "
                        f"price; {tax_note}), contractor net AED {_money(totals['contractor_net_aed'])}. "
                        f"Rounding: {totals['rounding_rule']}. Sources: " + ", ".join(c["id"] for c in citations)
                    )
                    formula.update({
                        "job_id": job["job_id"],
                        "base_price_aed": float(totals["agreed_price_aed"]),
                        "platform_fee_aed": float(totals["fee_aed"]),
                        "vat_aed": float(totals["vat_aed"]),
                        "contractor_net_aed": float(totals["contractor_net_aed"]),
                        "hold_total_aed": float(totals["hold_total_aed"]),
                        "tax_inclusive": totals["tax_inclusive"],
                    })
            _cite_formula_citations(formula, citations, retrieved)
            return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}

        # ---- bids ----
        if bid_intent and not formula_intent:
            if job is None:
                if bids:
                    _cite(citations, "bid", bids[0]["bid_id"], "a bid visible to you")
                    answer = f"There are {len(bids)} bids visible to you; no specific job could be matched."
                else:
                    answer = "No bids are visible to your account."
            else:
                _cite(citations, "job", job["job_id"], f"{job['trade_category']} job in {job['status']}")
                job_bids = [b for b in bids if b["job_id"] == job["job_id"]]
                if not job_bids:
                    answer = (f"No bids are visible to you on job {job['job_id']} ({job['trade_category']}, "
                              f"{job['status']}). Source: {job['job_id']}.")
                else:
                    parts = []
                    for b in job_bids:
                        _cite(citations, "bid", b["bid_id"],
                              f"AED {b['amount_aed']} for {b['duration_days']} days, status {b['status']}")
                        parts.append(f"bid {b['bid_id']} by contractor {b['contractor_profile_id']}: "
                                     f"AED {_money(b['amount_aed'])}, {b['duration_days']} day(s), "
                                     f"status {b['status']}")
                    answer = (f"Job {job['job_id']} ({job['trade_category']}, {job['status']}) has "
                              f"{len(job_bids)} visible bid(s): " + "; ".join(parts) + ". Sources: "
                              + ", ".join(c["id"] for c in citations))
            _cite_formula_citations(formula, citations, retrieved)
            return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}

        # ---- fee / VAT / net figures for a job ----
        if job is not None and not use_explicit and (formula_intent or state_intent or trade or "job" in lower):
            totals = escrow_adapter.job_totals(conn, job)
            _job_citations(conn, job, citations)
            figures, source_kind = _figures_for_job(conn, job)
            formula.update({
                "job_id": job["job_id"],
                "base_price_aed": figures["base_price_aed"],
                "platform_fee_aed": figures["platform_fee_aed"],
                "vat_aed": figures["vat_aed"],
                "contractor_net_aed": figures["contractor_net_aed"],
                "hold_total_aed": figures["hold_total_aed"],
                "tax_inclusive": figures["tax_inclusive"],
            })
            state_line = (f"Job {job['job_id']} ({job['trade_category']}) in {job['location_text']} is "
                          f"{job['status']}. Description: {job['description']}. Preferred date "
                          f"{job['preferred_date']}, budget AED {_money(job['budget_aed'])}.")
            if totals is not None:
                money_line = (
                    f" Frozen figures from hold {totals['hold_id']}: agreed price AED "
                    f"{_money(totals['agreed_price_aed'])}, platform fee AED {_money(totals['fee_aed'])} "
                    f"({float(fee_rate) * 100:.2f}% of the job price), VAT AED {_money(totals['vat_aed'])} "
                    f"({float(vat_rate) * 100:.2f}% on the whole job price), contractor net AED "
                    f"{_money(totals['contractor_net_aed'])}. Rounding: {totals['rounding_rule']}."
                )
            else:
                money_line = (
                    f" On its budget of AED {_money(job['budget_aed'])}, the platform fee is AED "
                    f"{_money(quote_value(figures, 'platform_fee_aed'))} ({float(fee_rate) * 100:.2f}%), "
                    f"VAT is AED {_money(quote_value(figures, 'vat_aed'))} ({float(vat_rate) * 100:.2f}% on "
                    f"the whole job price), and contractor net is AED "
                    f"{_money(quote_value(figures, 'contractor_net_aed'))}; source: {figures['source']}."
                )
            answer = state_line + money_line + " Sources: " + ", ".join(c["id"] for c in citations)
            _cite_formula_citations(formula, citations, retrieved)
            return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}

        # ---- general formula question with no job ----
        if formula_intent or not jobs:
            _cite(citations, "formula", "formula:platform_fee_vat_net",
                  "built-in Handy formulas computed in code")
            answer = (
                f"Handy's formulas (country {country_code}, currency {currency_code}): the platform fee is "
                f"{float(fee_rate) * 100:.2f}% of the job price; VAT is {float(vat_rate) * 100:.2f}% of "
                f"the whole job price (not the platform fee), added on top unless the price is "
                f"tax-inclusive; the contractor net is the job price less the platform fee (less VAT when "
                f"tax-inclusive). Rounding: {money.ROUNDING_RULE}."
            )
            explicit_amount = _extract_amount(question)
            if explicit_amount is not None:
                tax_inclusive_q = ("inclusive" in lower or "includes vat" in lower
                                   or "including vat" in lower)
                quote = money.quote(explicit_amount, tax_inclusive=tax_inclusive_q)
                formula.update({
                    "base_price_aed": float(quote["agreed_price_aed"]),
                    "platform_fee_aed": float(quote["fee_aed"]),
                    "vat_aed": float(quote["vat_aed"]),
                    "contractor_net_aed": float(quote["contractor_net_aed"]),
                    "hold_total_aed": float(quote["hold_total_aed"]),
                    "tax_inclusive": quote["tax_inclusive"],
                })
                answer += (
                    f" For a job price of AED {_money(explicit_amount)}"
                    f"{' (tax-inclusive)' if tax_inclusive_q else ''}: platform fee AED "
                    f"{_money(quote['fee_aed'])}, VAT AED {_money(quote['vat_aed'])}, contractor net AED "
                    f"{_money(quote['contractor_net_aed'])} (customer total held AED "
                    f"{_money(quote['hold_total_aed'])})."
                )
            answer += " Source: formula:platform_fee_vat_net."
            _cite_formula_citations(formula, citations, retrieved)
            return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}

        # ---- fallback: list the visible jobs and their states ----
        parts = []
        for job in jobs[:8]:
            _cite(citations, "job", job["job_id"], f"{job['trade_category']} job in {job['status']}")
            parts.append(f"{job['job_id']} ({job['trade_category']}) is {job['status']}")
        answer = "Visible jobs: " + "; ".join(parts) + ". Sources: " + ", ".join(c["id"] for c in citations)
        _cite_formula_citations(formula, citations, retrieved)
        return {"answer": answer, "citations": citations, "formula": _formula_text(formula)}



def _formula_text(formula: dict) -> str:
    """Render the built-in formulas and any computed figures as one text block."""
    fee_pct = float(formula["platform_fee_rate"]) * 100
    vat_pct = float(formula["vat_rate"]) * 100
    text = (
        f"Platform fee = job price x {fee_pct:.2f}% (PLATFORM_RATE_PLATFORM_FEE); "
        f"VAT = whole job price x {vat_pct:.2f}% (PLATFORM_TAX_RATE), not the platform fee "
        f"(on the inclusive price when tax_inclusive); "
        f"contractor net = job price - platform fee (less VAT when tax-inclusive). "
        f"Country {formula['country']}, currency {formula['currency']}, rounding: {formula['rounding']}."
    )
    if "base_price_aed" in formula:
        text += (
            f" Job price AED {formula['base_price_aed']:.2f} -> platform fee AED "
            f"{formula['platform_fee_aed']:.2f}, VAT AED {formula['vat_aed']:.2f}, contractor net AED "
            f"{formula['contractor_net_aed']:.2f}, customer total held AED "
            f"{formula['hold_total_aed']:.2f}"
            + (" (tax-inclusive price)." if formula.get("tax_inclusive") else " (VAT added on top).")
        )
        if formula.get("job_id"):
            text += f" Source job: {formula['job_id']}."
    return text


def quote_value(figures: dict, key: str):
    return figures.get(key)


def _cite_formula_citations(formula: dict, citations: list, retrieved: list) -> None:
    if not formula.get("platform_fee_formula"):
        return
    if not any(c["type"] == "formula" for c in citations):
        _cite(citations, "formula", "formula:platform_fee_vat_net",
              "built-in Handy formulas computed in code from PLATFORM_RATE_PLATFORM_FEE and PLATFORM_TAX_RATE")
    for hit in retrieved:
        if hit["kind"] in ("job", "bid", "hold", "ledger", "certificate", "invoice"):
            _cite(citations, hit["kind"], hit["id"], hit["text"][:160])
