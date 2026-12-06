#!/bin/sh
# Migrate against the persistent disk, then serve. Failure refuses boot.
set -e
python -c "from app.migrations import upgrade_head; upgrade_head()"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
