"""payment_escrow adapter: exact Decimal fee quote, hold, release and refund.

Adapts the block's fee_quote / hold / release / refund semantics with exact
Decimal fee math frozen at hold time.  Handy's own AED ledger persists the
resulting lines; no external capture or split is used (outside pilot level).
The hold row is never updated after it is created.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from .. import config, money

D = Decimal


def _dec(value) -> Decimal:
    return money.round_fils(Decimal(str(value)))


def fee_quote(price, tax_inclusive: bool = False) -> dict:
    return money.quote(Decimal(str(price)), bool(tax_inclusive))


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def get_hold(conn, job_id: str):
    return conn.execute("SELECT * FROM holds WHERE job_id=?", (job_id,)).fetchone()


def _adjustment_sums(conn, job_id: str) -> dict:
    rows = conn.execute(
        "SELECT entry_type, amount_aed FROM ledger WHERE job_id=? AND entry_type IN "
        "('adjustment_platform_fee','adjustment_vat','adjustment_contractor_net')",
        (job_id,),
    ).fetchall()
    sums = {"fee": D("0.00"), "vat": D("0.00"), "net": D("0.00")}
    for row in rows:
        if row["entry_type"] == "adjustment_platform_fee":
            sums["fee"] += Decimal(row["amount_aed"])
        elif row["entry_type"] == "adjustment_vat":
            sums["vat"] += Decimal(row["amount_aed"])
        elif row["entry_type"] == "adjustment_contractor_net":
            sums["net"] += Decimal(row["amount_aed"])
    return {k: money.round_fils(v) for k, v in sums.items()}


def job_totals(conn, job) -> dict | None:
    """The job's money figures: the frozen hold plus any posted invoice adjustments."""
    hold = get_hold(conn, job["job_id"])
    if not hold:
        return None
    adj = _adjustment_sums(conn, job["job_id"])
    agreed_base = _dec(hold["agreed_price_aed"])
    fee = money.round_fils(_dec(hold["fee_aed"]) + adj["fee"])
    vat = money.round_fils(_dec(hold["vat_aed"]) + adj["vat"])
    net = money.round_fils(_dec(hold["contractor_net_aed"]) + adj["net"])
    tax_inclusive = bool(hold["tax_inclusive"])
    delta_price = money.round_fils(adj["net"] + adj["fee"] + (adj["vat"] if tax_inclusive else D("0.00")))
    agreed = money.round_fils(agreed_base + delta_price)
    return {
        "hold_id": hold["hold_id"],
        "job_id": job["job_id"],
        "agreed_price_aed": agreed,
        "fee_aed": fee,
        "vat_aed": vat,
        "contractor_net_aed": net,
        "hold_total_aed": money.round_fils(net + fee + vat),
        "currency": hold["currency"],
        "tax_inclusive": tax_inclusive,
        "rounding_rule": hold["rounding_rule"],
        "fee_rate": hold["fee_rate"],
        "tax_rate": hold["tax_rate"],
        "original_agreed_price_aed": agreed_base,
        "adjustment_delta_price_aed": delta_price,
        "hold": hold,
    }


def verify_totals(totals: dict) -> bool:
    """The product's own check of its figures; any failure refuses the action."""
    if totals is None:
        return False
    try:
        agreed = Decimal(str(totals["agreed_price_aed"]))
        fee = Decimal(str(totals["fee_aed"]))
        vat = Decimal(str(totals["vat_aed"]))
        net = Decimal(str(totals["contractor_net_aed"]))
        held = Decimal(str(totals["hold_total_aed"]))
    except Exception:
        return False
    if fee < 0 or vat < 0:
        return False
    if money.round_fils(net + fee + vat) != money.round_fils(held):
        return False
    expected = agreed if totals["tax_inclusive"] else agreed + vat
    return money.round_fils(held) == money.round_fils(expected)


def create_hold(conn, actor: dict | None, job, price: Decimal, tax_inclusive: bool) -> tuple:
    quote = fee_quote(price, tax_inclusive)
    hold_id = _new_id("hld")
    created_at = config.now_iso()
    conn.execute(
        "INSERT INTO holds(hold_id, job_id, agreed_price_aed, fee_aed, vat_aed, contractor_net_aed, "
        "hold_total_aed, currency, tax_inclusive, rounding_rule, fee_rate, tax_rate, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (hold_id, job["job_id"], f"{quote['agreed_price_aed']:.2f}", f"{quote['fee_aed']:.2f}",
         f"{quote['vat_aed']:.2f}", f"{quote['contractor_net_aed']:.2f}", f"{quote['hold_total_aed']:.2f}",
         quote["currency"], 1 if quote["tax_inclusive"] else 0, quote["rounding_rule"],
         str(quote["fee_rate"]), str(quote["tax_rate"]), created_at),
    )
    conn.execute(
        "INSERT INTO ledger(entry_id, job_id, hold_id, contractor_profile_id, entry_type, amount_aed, "
        "currency, actor_user_id, created_at, entry_group, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_new_id("led"), job["job_id"], hold_id, job["awarded_contractor_profile_id"], "hold",
         f"{quote['hold_total_aed']:.2f}", quote["currency"],
         actor.get("user_id") if actor else None, created_at, hold_id,
         "payment hold frozen at award"),
    )
    return conn.execute("SELECT * FROM holds WHERE hold_id=?", (hold_id,)).fetchone(), quote


def _entry(conn, actor, job, hold_id, entry_type: str, amount: Decimal, group_id: str, note: str) -> str:
    entry_id = _new_id("led")
    conn.execute(
        "INSERT INTO ledger(entry_id, job_id, hold_id, contractor_profile_id, entry_type, amount_aed, "
        "currency, actor_user_id, created_at, entry_group, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (entry_id, job["job_id"], hold_id, job["awarded_contractor_profile_id"], entry_type,
         f"{money.round_fils(amount):.2f}", money.currency(),
         actor.get("user_id") if actor else None, config.now_iso(), group_id, note),
    )
    return entry_id


def has_release(conn, job_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ledger WHERE job_id=? AND entry_type LIKE 'release_%' LIMIT 1", (job_id,)
    ).fetchone()
    return row is not None


def has_refund(conn, job_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ledger WHERE job_id=? AND entry_type LIKE 'refund_%' LIMIT 1", (job_id,)
    ).fetchone()
    return row is not None


def release(conn, actor: dict | None, job, totals: dict) -> dict:
    if not verify_totals(totals):
        raise RuntimeError("internal totals check failed before release; nothing was stored")
    group_id = _new_id("rel")
    net_id = _entry(conn, actor, job, totals["hold_id"], "release_contractor_net",
                    _dec(totals["contractor_net_aed"]), group_id, "contractor net released")
    fee_id = _entry(conn, actor, job, totals["hold_id"], "release_platform_fee",
                    _dec(totals["fee_aed"]), group_id, "platform fee earned")
    vat_id = _entry(conn, actor, job, totals["hold_id"], "release_vat",
                    _dec(totals["vat_aed"]), group_id, "VAT government liability")
    return {"release_id": group_id, "entry_ids": [net_id, fee_id, vat_id]}


def refund(conn, actor: dict | None, job, totals: dict) -> dict:
    if not verify_totals(totals):
        raise RuntimeError("internal totals check failed before refund; nothing was stored")
    group_id = _new_id("rfd")
    net_id = _entry(conn, actor, job, totals["hold_id"], "refund_contractor_net",
                    -_dec(totals["contractor_net_aed"]), group_id, "contractor net refunded")
    fee_id = _entry(conn, actor, job, totals["hold_id"], "refund_platform_fee",
                    -_dec(totals["fee_aed"]), group_id, "platform fee refunded")
    vat_id = _entry(conn, actor, job, totals["hold_id"], "refund_vat",
                    -_dec(totals["vat_aed"]), group_id, "VAT refunded to customer")
    amount = money.round_fils(_dec(totals["contractor_net_aed"]) + _dec(totals["fee_aed"])
                              + _dec(totals["vat_aed"]))
    return {"refund_id": group_id, "refund_amount_aed": amount, "entry_ids": [net_id, fee_id, vat_id]}


def adjustment_lines(conn, actor: dict | None, job, hold_id: str, deltas: dict) -> dict:
    group_id = _new_id("adj")
    fee_id = _entry(conn, actor, job, hold_id, "adjustment_platform_fee",
                    _dec(deltas["adjustment_fee"]), group_id, "invoice correction: platform fee adjustment")
    vat_id = _entry(conn, actor, job, hold_id, "adjustment_vat",
                    _dec(deltas["adjustment_vat"]), group_id, "invoice correction: VAT adjustment")
    net_id = _entry(conn, actor, job, hold_id, "adjustment_contractor_net",
                    _dec(deltas["adjustment_net"]), group_id, "invoice correction: contractor net adjustment")
    return {"adjustment_id": group_id, "entry_ids": [net_id, fee_id, vat_id]}
