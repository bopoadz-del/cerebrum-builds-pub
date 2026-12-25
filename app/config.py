"""Deploy settings, read on every call so a restart is never needed to change one.

The settings read by each part of the product:
- DATA_DIR, DATABASE_URL: database_adapter
- AUTH_SECRET: auth_adapter
- FIRST_ADMIN_EMAIL, FIRST_ADMIN_PASSWORD, FIRST_ADMIN_NAME: bootstrap
- OFFICE_ALERT_EMAIL: alert_service
- PLATFORM_COUNTRY, PLATFORM_CURRENCY, PLATFORM_TAX_RATE: money.py via factory_stamped.money_settings
- PLATFORM_TIME_ZONE: day rules (default Asia/Dubai)
- STOCK_COVER_LOW_DAYS, STOCK_COUNT_DIFF_PERCENT: stock_adapter
- WORK_ORDER_SILENCE_DAYS: work-order no-answer rule
- WORKER_INTERVAL_SECONDS: in-process worker
- LOCAL_DRIVE_ROOT: file hashing scope
- AUDIT_CHAIN_SECRET: audit chain
- PUBLIC_BASE_URL: auth_adapter (base address of the one-time password reset link)
- EMAIL_PROVIDER, SENDGRID_API_KEY, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_URL, AWS_REGION, DEFAULT_FROM_EMAIL: email_adapter
- KIMI_API_KEY, MOONSHOT_API_KEY: chat_adapter
"""
from __future__ import annotations

import os
from pathlib import Path


def value(name: str, default: str | None = None) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return default
    raw = raw.strip()
    return raw if raw else default


def data_dir() -> Path:
    raw = value("DATA_DIR", "data") or "data"
    return Path(raw)


def database_url() -> str | None:
    return value("DATABASE_URL")


def auth_secret() -> str | None:
    return value("AUTH_SECRET")


def first_admin_settings() -> tuple[str | None, str | None, str | None]:
    return value("FIRST_ADMIN_EMAIL"), value("FIRST_ADMIN_PASSWORD"), value("FIRST_ADMIN_NAME")


def office_alert_email() -> str | None:
    return value("OFFICE_ALERT_EMAIL")


def timezone_name() -> str:
    return value("PLATFORM_TIME_ZONE", "Asia/Dubai") or "Asia/Dubai"


def int_setting(name: str, default: int) -> int:
    raw = value(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def float_setting(name: str, default: float) -> float:
    raw = value(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def stock_cover_low_days() -> int:
    return max(0, int_setting("STOCK_COVER_LOW_DAYS", 30))


def stock_count_diff_percent() -> float:
    return max(0.0, float_setting("STOCK_COUNT_DIFF_PERCENT", 10.0))


def work_order_silence_days() -> int:
    return max(0, int_setting("WORK_ORDER_SILENCE_DAYS", 3))


def worker_interval_seconds() -> int:
    return max(1, int_setting("WORKER_INTERVAL_SECONDS", 60))


def local_drive_root() -> str | None:
    return value("LOCAL_DRIVE_ROOT")


def audit_chain_secret() -> str | None:
    return value("AUDIT_CHAIN_SECRET")


def public_base_url() -> str:
    """The public base address of this deployment, used for links the product e-mails."""
    raw = value("PUBLIC_BASE_URL", "http://localhost:8000") or "http://localhost:8000"
    return raw.rstrip("/")


def email_settings() -> dict[str, str | None]:
    return {
        "provider": value("EMAIL_PROVIDER"),
        "sendgrid_api_key": value("SENDGRID_API_KEY"),
        "smtp_host": value("SMTP_HOST"),
        "smtp_port": value("SMTP_PORT"),
        "smtp_user": value("SMTP_USER"),
        "smtp_pass": value("SMTP_PASS"),
        "smtp_url": value("SMTP_URL"),
        "aws_region": value("AWS_REGION"),
        "default_from_email": value("DEFAULT_FROM_EMAIL"),
    }


def chat_api_key() -> tuple[str | None, str | None]:
    return value("KIMI_API_KEY"), value("MOONSHOT_API_KEY")
