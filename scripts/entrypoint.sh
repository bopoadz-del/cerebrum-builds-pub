#!/bin/sh
# Migrate against the persistent disk, then serve. A failed migration refuses boot.
set -eu
: "${PORT:=8000}"
python3 -c "from app.migrations import upgrade_head; upgrade_head()"
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers
