#!/bin/sh
# Calls the running product's /health with a short timeout and exits 0 only when the body reports healthy.
set -eu
URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"
python3 - "$URL" <<'PY'
import json
import sys
import urllib.request

url = sys.argv[1]
try:
    with urllib.request.urlopen(url, timeout=5) as resp:
        body = json.loads(resp.read().decode("utf-8"))
except Exception as exc:  # noqa: BLE001
    print(f"unhealthy: {exc}")
    sys.exit(1)
healthy = body.get("status") == "healthy" and body.get("database") is True
print(body.get("status", "unknown"))
sys.exit(0 if healthy else 1)
PY
