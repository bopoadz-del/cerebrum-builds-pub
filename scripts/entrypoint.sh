#!/bin/sh
# Migrate against the persistent disk, then serve. A migration failure refuses boot.
set -eu
python -c "from app.migrations import upgrade_head; upgrade_head()"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
