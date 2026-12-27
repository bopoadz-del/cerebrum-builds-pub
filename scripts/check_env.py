#!/usr/bin/env python3
"""Check the deployment settings CON101 reads before an image is built or run."""

from __future__ import annotations

import math
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import policy  # noqa: E402

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def check() -> list[str]:
    problems: list[str] = []

    data_dir = _raw("DATA_DIR")
    if not data_dir:
        problems.append("DATA_DIR must name a writable folder")
    else:
        try:
            folder = Path(data_dir).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=str(folder), prefix=".con101-check-", delete=True) as handle:
                handle.write(b"ok")
                handle.flush()
        except OSError as exc:
            problems.append(f"DATA_DIR is not writable: {exc}")

    secret = _raw("AUTH_SECRET")
    if not secret:
        problems.append("AUTH_SECRET is required and has no default")
    else:
        if len(secret.encode("utf-8")) < 32:
            problems.append("AUTH_SECRET must be at least 32 characters long")
        if len(set(secret)) < 8:
            problems.append("AUTH_SECRET must use at least 8 distinct characters")

    zone = _raw("TIME_ZONE") or policy.DEFAULT_TIME_ZONE
    try:
        ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        problems.append(f"TIME_ZONE is not a valid time zone: {zone!r}")

    public_base = _raw("PUBLIC_BASE_URL")
    if not public_base:
        problems.append("PUBLIC_BASE_URL must name the product's own http(s) address")
    else:
        parsed = urlparse(public_base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            problems.append("PUBLIC_BASE_URL must be a valid http:// or https:// address")

    platform_admin = _raw("PLATFORM_ADMIN_EMAIL")
    if not platform_admin:
        problems.append("PLATFORM_ADMIN_EMAIL must name the installation's first administrator e-mail")
    elif not _EMAIL.match(platform_admin.lower()):
        problems.append("PLATFORM_ADMIN_EMAIL must be a valid e-mail address")

    channel = _raw("NOTIFY_CHANNEL").lower() or "smtp"
    if channel not in policy.NOTIFICATION_CHANNELS:
        problems.append(
            f"NOTIFY_CHANNEL must be one of {', '.join(policy.NOTIFICATION_CHANNELS)}, not {channel!r}"
        )

    port_text = _raw("SMTP_PORT")
    port = 587
    if port_text:
        try:
            port = int(port_text)
            if not 1 <= port <= 65535:
                problems.append("SMTP_PORT must be a whole number from 1 to 65535")
        except ValueError:
            problems.append("SMTP_PORT must be a whole number from 1 to 65535")

    smtp_host = _raw("SMTP_HOST")
    smtp_user = _raw("SMTP_USER")
    smtp_pass = _raw("SMTP_PASS")
    smtp_url = _raw("SMTP_URL")
    default_from = _raw("DEFAULT_FROM_EMAIL")
    if default_from and not _EMAIL.match(default_from):
        problems.append("DEFAULT_FROM_EMAIL must be a valid e-mail address")
    if smtp_url:
        parsed = urlparse(smtp_url)
        if parsed.scheme.lower() not in ("smtp", "smtps", "smtp+starttls") or not parsed.hostname:
            problems.append("SMTP_URL must be smtp://, smtps:// or smtp+starttls:// with a host")
    elif channel in ("smtp", "email") and not smtp_host:
        problems.append("SMTP_HOST or SMTP_URL is required when NOTIFY_CHANNEL uses SMTP")
    if smtp_user and not smtp_pass:
        problems.append("SMTP_PASS is required when SMTP_USER is set")

    chat_timeout = _raw("CHAT_TIMEOUT_SECONDS")
    if chat_timeout:
        try:
            value = float(chat_timeout)
            if not math.isfinite(value) or value <= 0:
                problems.append("CHAT_TIMEOUT_SECONDS must be a positive number")
        except ValueError:
            problems.append("CHAT_TIMEOUT_SECONDS must be a positive number")

    provider = _raw("EMAIL_PROVIDER").lower()
    if provider and provider not in ("sendgrid", "ses", "smtp"):
        problems.append("EMAIL_PROVIDER must be sendgrid, ses or smtp when set")
    if provider == "sendgrid" and not _raw("SENDGRID_API_KEY"):
        problems.append("SENDGRID_API_KEY is required when EMAIL_PROVIDER=sendgrid")
    if provider == "ses" and not _raw("AWS_REGION"):
        problems.append("AWS_REGION is required when EMAIL_PROVIDER=ses")

    return problems


def main() -> int:
    problems = check()
    if problems:
        for problem in problems:
            print(f"ERROR: {problem}", file=sys.stderr)
        return 1
    print("Environment OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
