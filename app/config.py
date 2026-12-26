"""Deploy settings, read from the environment only.

No secret is written into code or files. When a required secret is not set, a random
process-local value is used so the product still starts; operators set the real values
(see README and .env.example). Values are never logged.
"""
from __future__ import annotations

import base64
import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    database_url: str
    auth_secret: str
    data_encryption_key: str
    time_zone: str
    first_admin_email: str
    max_upload_mb: int
    email_provider: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_url: str = ""
    sendgrid_api_key: str = ""
    aws_region: str = ""
    default_from_email: str = ""
    notify_webhook_url: str = ""
    notify_webhook_secret: str = ""
    openai_base_url: str = ""
    ai_model: str = ""
    generated_auth_secret: bool = False
    generated_encryption_key: bool = False

    @property
    def database_setting(self) -> str:
        return self.database_url or str(self.data_dir / "app.db")

    @property
    def assistant_root(self) -> Path:
        return self.data_dir / "assistant"

    @property
    def audit_waiting(self) -> Path:
        return self.data_dir / "audit_waiting"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir = Path(_env("DATA_DIR", "./data")).expanduser().resolve()
    auth_secret = _env("AUTH_SECRET")
    generated_auth = False
    if len(auth_secret) < 32:
        # A random secret for this process only. Operators set AUTH_SECRET for stable sessions.
        auth_secret = secrets.token_urlsafe(48)
        generated_auth = True
    enc = _env("DATA_ENCRYPTION_KEY")
    generated_enc = False
    if not enc:
        enc = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        generated_enc = True
    try:
        max_mb = int(_env("MAX_UPLOAD_MB", "25") or "25")
    except ValueError:
        max_mb = 25
    try:
        smtp_port = int(_env("SMTP_PORT", "587") or "587")
    except ValueError:
        smtp_port = 587
    return Settings(
        data_dir=data_dir,
        database_url=_env("DATABASE_URL"),
        auth_secret=auth_secret,
        data_encryption_key=enc,
        time_zone=_env("TIME_ZONE", "UTC") or "UTC",
        first_admin_email=_env("FIRST_ADMIN_EMAIL").lower(),
        max_upload_mb=max(1, min(max_mb, 500)),
        email_provider=_env("EMAIL_PROVIDER").lower(),
        smtp_host=_env("SMTP_HOST"),
        smtp_port=smtp_port,
        smtp_user=_env("SMTP_USER"),
        smtp_pass=_env("SMTP_PASS"),
        smtp_url=_env("SMTP_URL"),
        sendgrid_api_key=_env("SENDGRID_API_KEY"),
        aws_region=_env("AWS_REGION"),
        default_from_email=_env("DEFAULT_FROM_EMAIL"),
        notify_webhook_url=_env("NOTIFY_WEBHOOK_URL"),
        notify_webhook_secret=_env("NOTIFY_WEBHOOK_SECRET"),
        openai_base_url=_env("OPENAI_BASE_URL"),
        ai_model=_env("AI_MODEL"),
        generated_auth_secret=generated_auth,
        generated_encryption_key=generated_enc,
    )


def reset_settings() -> None:
    get_settings.cache_clear()


def encryption_key_bytes(settings: Optional[Settings] = None) -> bytes:
    """A 32-byte AES-256-GCM key derived from DATA_ENCRYPTION_KEY."""
    import hashlib
    s = settings or get_settings()
    text = s.data_encryption_key
    # Accept a base64/hex 32-byte key directly, else derive one deterministically.
    for decoder in (lambda t: base64.urlsafe_b64decode(t + "=" * (-len(t) % 4)),
                    bytes.fromhex):
        try:
            raw = decoder(text)
            if isinstance(raw, (bytes, bytearray)) and len(raw) == 32:
                return bytes(raw)
        except Exception:
            pass
    return hashlib.sha256(text.encode("utf-8")).digest()
