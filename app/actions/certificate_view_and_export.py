"""In-platform certificate view and export.

SCOPE
READS:  caller input; the certificate record the route supplies for the
        referenced certificate; currency from app.money_settings.
WRITES: caller output only (the HTTP route persists the export record).
NEVER:  external accounting hooks, network egress, assumed figures.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

from app.actions._support import boolean, ok, refuse, text
from app.money_settings import MoneySettingMissing, currency

AUTHORED_BY = "codewhale exec"
CAPABILITY_ID = "certificate_view_and_export"
ENTITY = "certificate_view_and_export"
BLOCK_IDS = []

FIGURES = (
    "measured_amount",
    "gross_amount",
    "retention_amount",
    "delay_damages_amount",
    "vat_amount",
    "net_amount",
)

FIGURE_LABELS = (
    "retention_authority_label",
    "delay_damages_authority_label",
    "vat_authority_label",
    "authority_label",
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _figures(certificate, include_retention, include_delay):
    out = {}
    for name in FIGURES:
        if name == "retention_amount" and not include_retention:
            continue
        if name == "delay_damages_amount" and not include_delay:
            continue
        out[name] = certificate.get(name, 0)
    return out


def handle(payload):
    payload = dict(payload or {})
    action = text(payload.get("export_action") or "export")
    if action not in ("view", "export"):
        return refuse("unknown export action: %s" % action)

    fmt = text(payload.get("export_format") or "json").lower()
    if fmt not in ("json", "csv", "html"):
        return refuse("unsupported export format: %s" % fmt)

    certificate = payload.get("certificate") if isinstance(payload.get("certificate"), dict) else {}
    include_retention = boolean(payload.get("include_retention"))
    include_delay = boolean(payload.get("include_delay_damages"))
    try:
        unit = currency()
    except MoneySettingMissing as exc:
        return refuse("currency setting missing: %s" % exc)

    figures = _figures(certificate, include_retention, include_delay)
    labels = {name: certificate.get(name, "") for name in FIGURE_LABELS}
    document = {
        "certificate_reference": text(payload.get("certificate_reference")),
        "currency": unit,
        "figures": figures,
        "authority_labels": labels,
        "authority_label": labels.get("authority_label")
        or "layer 3: formulas",
        "generated_at": _now(),
    }

    if fmt == "json":
        content = json.dumps(document, indent=2, sort_keys=True)
        content_type = "application/json"
    elif fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["certificate_reference", document["certificate_reference"]])
        writer.writerow(["currency", unit])
        for name, value in figures.items():
            writer.writerow([name, value])
        for name, value in labels.items():
            writer.writerow([name, value])
        content = buffer.getvalue()
        content_type = "text/csv"
    else:
        rows = "".join(
            "<tr><td>%s</td><td>%s</td></tr>" % (name, value) for name, value in figures.items()
        )
        label_rows = "".join(
            "<tr><td>%s</td><td>%s</td></tr>" % (name, value)
            for name, value in labels.items()
            if value
        )
        content = (
            "<html><body><h1>Certificate %s</h1><p>Currency: %s</p>"
            "<table>%s</table><p>Authority: %s</p></body></html>"
        ) % (document["certificate_reference"], unit, rows, label_rows)
        content_type = "text/html"

    record = {
        "id": payload.get("id"),
        "certificate_reference": document["certificate_reference"],
        "export_format": fmt,
        "include_retention": include_retention,
        "include_delay_damages": include_delay,
        "content_type": content_type,
        "export_content": content,
        "generated_at": document["generated_at"],
        "export_action": action,
        "authority_label": document["authority_label"],
    }
    return ok(record)
