"""Every setting HireDesk reads, each from the deploy environment, read when it is needed.

Secrets have no default: AUTH_SECRET and the installation's first administrator settings are refused, naming the
setting, when they are not set.
"""

from __future__ import annotations

import os

from .errors import SettingMissing

_UNSET = object()


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    return value


def require(name: str, *, minimum: int = 1) -> str:
    value = (os.environ.get(name) or "").strip()
    if len(value) < minimum:
        raise SettingMissing(f"{name} is not set")
    return value


def data_dir() -> str:
    value = (os.environ.get("DATA_DIR") or "").strip()
    if not value:
        value = os.path.join(os.getcwd(), "data")
    os.makedirs(value, exist_ok=True)
    return value


def database_file() -> str:
    return os.path.join(data_dir(), "hiredesk.db")


def auth_secret() -> str:
    value = (os.environ.get("AUTH_SECRET") or "").strip()
    if len(value) < 32:
        raise SettingMissing("AUTH_SECRET is not set, or is shorter than 32 characters")
    return value


def install_admin_email() -> str | None:
    value = (os.environ.get("INSTALL_ADMIN_EMAIL") or "").strip()
    return value or None


def install_admin_setup_code() -> str | None:
    value = (os.environ.get("INSTALL_ADMIN_SETUP_CODE") or "").strip()
    return value or None


def platform_base_url() -> str:
    value = (os.environ.get("PLATFORM_BASE_URL") or "").strip()
    return value.rstrip("/")


def mail_from() -> str:
    return (os.environ.get("MAIL_FROM") or "").strip() or "hiredesk@localhost"


def smtp_url() -> str:
    url = (os.environ.get("SMTP_URL") or "").strip()
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = (os.environ.get("SMTP_PASS") or "").strip()
    if url and user and "://" in url:
        scheme, _, rest = url.partition("://")
        if "@" not in rest.split("/")[0]:
            from urllib.parse import quote
            url = f"{scheme}://{quote(user, safe='')}:{quote(password, safe='')}@{rest}"
    return url


def smtp_user() -> str:
    return (os.environ.get("SMTP_USER") or "").strip()


def smtp_pass() -> str:
    return (os.environ.get("SMTP_PASS") or "").strip()


def chat_api_key() -> str:
    return ((os.environ.get("KIMI_API_KEY") or "").strip() or (os.environ.get("MOONSHOT_API_KEY") or "").strip())
