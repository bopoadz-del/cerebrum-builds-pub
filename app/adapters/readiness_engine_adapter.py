"""readiness_engine adapter: per-trade required certificate checklist.

Each trade has a required certificate set; the contractor's per-certificate
approval state is evaluated against it.  The gate passes only when every
required certificate is approved and unexpired, else it fails listing the unmet
requirements by name.
"""

from __future__ import annotations

from .. import config

REQUIRED_CERTIFICATES = {
    "plumbing": ["trade_license"],
    "painting": ["trade_license"],
    "carpentry": ["trade_license"],
    "delivery_driving": ["driving_licence"],
}


def catalogue() -> dict:
    return {trade: list(types) for trade, types in REQUIRED_CERTIFICATES.items()}


def required_for(trade: str) -> list[str]:
    return list(REQUIRED_CERTIFICATES.get(trade, []))


def evaluate_certificates(certs, trade: str, today_iso: str | None = None) -> dict:
    today_iso = today_iso or config.local_today().isoformat()
    required = required_for(trade)
    satisfied = []
    unmet = []
    state_map = {}
    for cert_type in required:
        matching = [c for c in certs if c["trade_category"] == trade and c["certificate_type"] == cert_type]
        approved_valid = [
            c for c in matching
            if c["status"] == "approved" and str(c["expires_on"]) >= today_iso
        ]
        if approved_valid:
            satisfied.append(cert_type)
            state_map[cert_type] = "approved"
            continue
        if not matching:
            unmet.append(f"missing {cert_type}")
            state_map[cert_type] = "missing"
            continue
        latest = sorted(matching, key=lambda c: (c["updated_at"], c["certificate_id"]))[-1]
        if latest["status"] == "approved":
            unmet.append(f"{cert_type} expired on {latest['expires_on']}")
            state_map[cert_type] = "expired"
        else:
            unmet.append(f"{cert_type} is {latest['status']}")
            state_map[cert_type] = latest["status"]
    return {
        "passed": len(unmet) == 0,
        "trade_category": trade,
        "required": required,
        "satisfied": satisfied,
        "unmet": unmet,
        "state": state_map,
    }


def evaluate(conn, contractor_profile_id: str, trade: str) -> dict:
    certs = conn.execute(
        "SELECT * FROM certificates WHERE contractor_profile_id=?", (contractor_profile_id,)
    ).fetchall()
    return evaluate_certificates(certs, trade)


def run(action: str = "evaluate", checklist=None, state=None, **kwargs):
    """Block-shaped evaluate(checklist, state)."""
    if action != "evaluate":
        raise ValueError(f"unknown readiness_engine action: {action}")
    if checklist is not None and state is not None:
        unmet = []
        for item in checklist:
            ident = item.get("id")
            if item.get("required", False) and not state.get(ident):
                unmet.append(ident)
        return {"result": {"passed": not unmet, "unmet": unmet}}
    return {"result": evaluate(kwargs["conn"], kwargs["contractor_profile_id"], kwargs["trade"])}
