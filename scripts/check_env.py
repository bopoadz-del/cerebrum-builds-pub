#!/usr/bin/env python3
"""Refuse deployment when AUTH_SECRET or AUDIT_SECRET is missing or short.

Reports the defaults for country, currency, tax rate and timezone.  An empty,
missing or default setup code is treated as no first administrator (never a
boot failure).  Exits non-zero only when a required secret is missing or weak.
"""

from __future__ import annotations

import os
import sys

DEFAULT_CODES = {
    "", "changeme", "change-me", "default", "setup", "setup-code", "open-code",
    "admin-setup-code", "secret", "password", "test", "example", "replace-me",
    "your-code-here", "todo", "admin", "123456",
}


def _usable(value: str) -> bool:
    return bool(value) and len(value) >= 8 and value.strip().lower() not in DEFAULT_CODES


def main() -> int:
    problems: list[str] = []
    for name in ("AUTH_SECRET", "AUDIT_SECRET"):
        value = (os.environ.get(name) or "").strip()
        if not value:
            problems.append(f"{name} is not set")
        elif len(value.encode("utf-8")) < 32 or len(set(value)) < 8:
            problems.append(f"{name} must be at least 32 characters of random text")
    data_dir = os.environ.get("DATA_DIR") or "./data"
    print(f"DATA_DIR={data_dir}")
    print(f"PLATFORM_COUNTRY={os.environ.get('PLATFORM_COUNTRY') or 'AE'} (default AE)")
    print(f"PLATFORM_CURRENCY={os.environ.get('PLATFORM_CURRENCY') or 'AED'} (default AED)")
    print(f"PLATFORM_TAX_RATE={os.environ.get('PLATFORM_TAX_RATE') or '0.05'} (default 0.05)")
    print(f"SHOP_TIMEZONE={os.environ.get('SHOP_TIMEZONE') or 'Asia/Dubai'} (default Asia/Dubai)")
    print(f"PLATFORM_PUBLIC_URL={os.environ.get('PLATFORM_PUBLIC_URL') or 'http://localhost:8000'}")
    open_code = (os.environ.get("SHOP_OPEN_SETUP_CODE") or "").strip()
    if _usable(open_code):
        print("SHOP_OPEN_SETUP_CODE=set")
    else:
        print("SHOP_OPEN_SETUP_CODE is empty, missing or a placeholder: no shop can be opened until a long random code is set")
    admin_email = (os.environ.get("PLATFORM_ADMIN_EMAIL") or "").strip()
    admin_code = (os.environ.get("PLATFORM_ADMIN_SETUP_CODE") or "").strip()
    if admin_email and _usable(admin_code):
        print(f"first administrator configured for {admin_email}")
    else:
        print("no first administrator configured: PLATFORM_ADMIN_EMAIL and a long random PLATFORM_ADMIN_SETUP_CODE open the claim")
    if problems:
        for line in problems:
            sys.stderr.write("check_env: " + line + "\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
