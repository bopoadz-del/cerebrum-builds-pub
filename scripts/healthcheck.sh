#!/bin/sh
# Calls /health with a timeout and exits non-zero when status is not healthy.
set -eu
URL="${HEALTH_URL:-http://127.0.0.1:${PORT:-8000}/health}"
python3 - "$URL" <<'PY'
import json, sys, urllib.request
url = sys.argv[1]
try:
    with urllib.request.urlopen(url, timeout=5) as r:
        data = json.loads(r.read().decode("utf-8"))
except Exception as exc:
    print(f"unhealthy: {exc}", file=sys.stderr)
    sys.exit(1)
status = data.get("status")
print(json.dumps(data, sort_keys=True))
sys.exit(0 if status == "healthy" else 1)
PY
