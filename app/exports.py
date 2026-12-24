"""CSV and PDF exports of jobs, bids and invoices with role scoping and filters.

The export carries the same figures as the records - price, fee, VAT, net - with
currency and VAT stated, applies the caller's role scope (never another
customer's data), filters by date range, status, trade and contractor email,
and records one audit entry per export.
"""

from __future__ import annotations

import base64
import csv
import io

from fastapi import APIRouter, Request

from . import audit as audit_mod, config, db, money, rbac, security
from .adapters import payment_escrow_adapter as escrow_adapter
from .models import (
    EXPORT_FORMATS,
    EXPORT_KINDS,
    JOB_STATUSES,
    TRADE_CATEGORIES,
    parse_date_query,
    read_json_object,
    request_parameters,
    require_fixed,
    unprocessable,
)

router = APIRouter()

from fastapi.responses import JSONResponse  # noqa: E402  (kept for type parity)


def _money_text(value) -> str:
    if value is None:
        return ""
    return money.format_amount(value)


def _profile_email(conn, profile_id) -> str:
    if not profile_id:
        return ""
    row = conn.execute(
        "SELECT u.email FROM parties p JOIN users u ON u.user_id = p.user_id WHERE p.profile_id=?",
        (profile_id,),
    ).fetchone()
    return row["email"] if row else ""


def _in_date_range(timestamp: str, date_from, date_to) -> bool:
    day = config.local_date_of(timestamp)
    if date_from and day < date_from:
        return False
    if date_to and day > date_to:
        return False
    return True


def _filters(params: dict) -> dict:
    kind = require_fixed(params.get("kind"), "kind", EXPORT_KINDS)
    fmt = require_fixed(params.get("format"), "format", EXPORT_FORMATS)
    status = require_fixed(params.get("status"), "status", JOB_STATUSES, required=False)
    trade = require_fixed(params.get("trade_category"), "trade_category", TRADE_CATEGORIES, required=False)
    date_from = parse_date_query(params.get("date_from"), "date_from")
    date_to = parse_date_query(params.get("date_to"), "date_to")
    if date_from and date_to and date_from > date_to:
        raise unprocessable("date_from", "must not be after date_to")
    contractor_email = (params.get("contractor_email") or "").strip().lower() or None
    return {"kind": kind, "format": fmt, "status": status, "trade_category": trade,
            "date_from": date_from, "date_to": date_to, "contractor_email": contractor_email}


def _job_scope_for_contractor_email(conn, job, contractor_email: str | None) -> bool:
    if not contractor_email:
        return True
    awarded_profile = job["awarded_contractor_profile_id"]
    return bool(awarded_profile) and _profile_email(conn, awarded_profile).lower() == contractor_email


def _collect_jobs(conn, user, f: dict) -> tuple[list[dict], list[str]]:
    rows = rbac.visible_jobs(conn, user)
    out = []
    for row in rows:
        if f["status"] and row["status"] != f["status"]:
            continue
        if f["trade_category"] and row["trade_category"] != f["trade_category"]:
            continue
        if not _in_date_range(row["created_at"], f["date_from"], f["date_to"]):
            continue
        if not _job_scope_for_contractor_email(conn, row, f["contractor_email"]):
            continue
        totals = escrow_adapter.job_totals(conn, row) or {}
        out.append({
            "row": row,
            "customer_email": _profile_email(conn, row["customer_profile_id"]),
            "contractor_email": _profile_email(conn, row["awarded_contractor_profile_id"]),
            "totals": totals,
        })
    return out, []


def _collect_bids(conn, user, f: dict) -> tuple[list[dict], list[str]]:
    bids = rbac.visible_bids(conn, user)
    out = []
    for bid in bids:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (bid["job_id"],)).fetchone()
        if not job:
            continue
        if f["status"] and job["status"] != f["status"]:
            continue
        if f["trade_category"] and job["trade_category"] != f["trade_category"]:
            continue
        if not _in_date_range(bid["created_at"], f["date_from"], f["date_to"]):
            continue
        bidder_email = _profile_email(conn, bid["contractor_profile_id"])
        if f["contractor_email"] and bidder_email.lower() != f["contractor_email"]:
            continue
        out.append({"row": bid, "job": job, "contractor_email": bidder_email})
    return out, []


def _collect_invoices(conn, user, f: dict) -> tuple[list[dict], list[str]]:
    invoices = rbac.visible_invoices(conn, user)
    out = []
    for invoice in invoices:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (invoice["job_id"],)).fetchone()
        if not job:
            continue
        if f["status"] and job["status"] != f["status"]:
            continue
        if f["trade_category"] and job["trade_category"] != f["trade_category"]:
            continue
        if not _in_date_range(invoice["issued_at"], f["date_from"], f["date_to"]):
            continue
        if not _job_scope_for_contractor_email(conn, job, f["contractor_email"]):
            continue
        out.append({"row": invoice, "job": job,
                    "contractor_email": _profile_email(conn, job["awarded_contractor_profile_id"])})
    return out, []


def _build_csv(columns: list[str], rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col, "") for col in columns})
    return buffer.getvalue()


def _build_pdf(title: str, subtitle_lines: list[str], columns: list[str], rows: list[dict]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=24, rightMargin=24,
                            topMargin=24, bottomMargin=24, title=title)
    styles = getSampleStyleSheet()
    story = [Paragraph(title, styles["Title"])]
    for line in subtitle_lines:
        story.append(Paragraph(line, styles["Normal"]))
    story.append(Spacer(1, 8))
    table_data = [columns]
    for row in rows:
        table_data.append([str(row.get(col, ""))[:60] for col in columns])
    table = Table(table_data, repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    doc.build(story)
    return buffer.getvalue()


@router.get("/v1/exports")
async def export_records(request: Request):
    user = security.current_user(request)
    params = await request_parameters(request)
    f = _filters(params)
    vat_rate = money.tax_rate()
    fee_rate = money.platform_fee_rate()
    country_code = money.country()
    vat_text = f"{vat_rate * 100:.2f}%"
    fee_text = f"{fee_rate * 100:.2f}%"
    with db.transaction() as conn:
        if f["kind"] == "jobs":
            collected, _ = _collect_jobs(conn, user, f)
            columns = ["job_id", "trade_category", "description", "location_text", "preferred_date",
                       "status", "budget_aed", "agreed_price_aed", "fee_aed", "vat_aed",
                       "contractor_net_aed", "currency", "country", "vat_rate", "platform_fee_rate",
                       "rounding_rule", "customer_email", "contractor_email", "created_at"]
            rows = []
            for item in collected:
                row = item["row"]
                totals = item["totals"] or {}
                rows.append({
                    "job_id": row["job_id"], "trade_category": row["trade_category"],
                    "description": row["description"], "location_text": row["location_text"],
                    "preferred_date": row["preferred_date"], "status": row["status"],
                    "budget_aed": _money_text(row["budget_aed"]),
                    "agreed_price_aed": _money_text(totals.get("agreed_price_aed")),
                    "fee_aed": _money_text(totals.get("fee_aed")),
                    "vat_aed": _money_text(totals.get("vat_aed")),
                    "contractor_net_aed": _money_text(totals.get("contractor_net_aed")),
                    "currency": row["currency"], "country": country_code, "vat_rate": vat_text,
                    "platform_fee_rate": fee_text, "rounding_rule": money.ROUNDING_RULE,
                    "customer_email": item["customer_email"],
                    "contractor_email": item["contractor_email"], "created_at": row["created_at"],
                })
        elif f["kind"] == "bids":
            collected, _ = _collect_bids(conn, user, f)
            columns = ["bid_id", "job_id", "contractor_profile_id", "contractor_email", "amount_aed",
                       "currency", "country", "duration_days", "note", "status", "job_status", "trade_category",
                       "created_at", "vat_rate", "platform_fee_rate"]
            rows = []
            for item in collected:
                bid = item["row"]
                job = item["job"]
                rows.append({
                    "bid_id": bid["bid_id"], "job_id": bid["job_id"],
                    "contractor_profile_id": bid["contractor_profile_id"],
                    "contractor_email": item["contractor_email"],
                    "amount_aed": _money_text(bid["amount_aed"]), "currency": bid["currency"], "country": country_code,
                    "duration_days": bid["duration_days"], "note": bid["note"] or "",
                    "status": bid["status"], "job_status": job["status"],
                    "trade_category": job["trade_category"], "created_at": bid["created_at"],
                    "vat_rate": vat_text, "platform_fee_rate": fee_text,
                })
        else:
            collected, _ = _collect_invoices(conn, user, f)
            columns = ["invoice_id", "job_id", "version", "kind", "status", "job_status",
                       "trade_category", "agreed_price_aed", "fee_aed", "vat_aed", "contractor_net_aed",
                       "currency", "country", "vat_rate", "platform_fee_rate", "rounding_rule",
                       "contractor_email", "issued_at"]
            rows = []
            for item in collected:
                inv = item["row"]
                job = item["job"]
                rows.append({
                    "invoice_id": inv["invoice_id"], "job_id": inv["job_id"], "version": inv["version"],
                    "kind": inv["kind"], "status": inv["status"], "job_status": job["status"],
                    "trade_category": job["trade_category"],
                    "agreed_price_aed": _money_text(inv["agreed_price_aed"]),
                    "fee_aed": _money_text(inv["fee_aed"]), "vat_aed": _money_text(inv["vat_aed"]),
                    "contractor_net_aed": _money_text(inv["contractor_net_aed"]),
                    "currency": inv["currency"], "country": country_code, "vat_rate": vat_text,
                    "platform_fee_rate": fee_text,
                    "rounding_rule": inv["rounding_rule"] or money.ROUNDING_RULE,
                    "contractor_email": item["contractor_email"], "issued_at": inv["issued_at"],
                })
        day = config.local_today().isoformat()
        filename = f"handy-{f['kind']}-{day}.{f['format']}"
        if f["format"] == "csv":
            content = _build_csv(columns, rows)
            media_type = "text/csv"
        else:
            subtitle = [
                f"Country: {country_code}",
                f"Currency: AED",
                f"VAT: {vat_text} on the whole job price (PLATFORM_TAX_RATE)",
                f"Platform fee: {fee_text} of the job price (PLATFORM_RATE_PLATFORM_FEE)",
                f"Rounding: {money.ROUNDING_RULE}",
                f"Rows: {len(rows)}",
            ]
            pdf_bytes = _build_pdf(f"Handy {f['kind']} export", subtitle, columns, rows)
            content = base64.b64encode(pdf_bytes).decode("ascii")
            media_type = "application/pdf"
        audit_info = {
            "kind": f["kind"], "format": f["format"], "row_count": len(rows),
            "filename": filename, "status": f["status"], "trade_category": f["trade_category"],
            "date_from": f["date_from"].isoformat() if f["date_from"] else None,
            "date_to": f["date_to"].isoformat() if f["date_to"] else None,
            "contractor_email": f["contractor_email"],
        }
        audit_mod.append(conn, user, f"export.{f['kind']}", "export", filename, before=None,
                         after=audit_info)
        if rbac.is_admin(user):
            rbac.audit_admin_override(conn, user, "export", filename, "export")
    return {"filename": filename, "media_type": media_type, "content": content, "row_count": len(rows)}
