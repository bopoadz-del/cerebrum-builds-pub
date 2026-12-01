#!/bin/sh
# Refuse to serve on an unmigrated database.
set -e
python3 -c "from app.migrations import upgrade_head; upgrade_head()"
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
