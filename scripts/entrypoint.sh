#!/bin/sh
# Boot: migrate the persistent disk, then serve. Failures refuse boot.
set -e
python3 -c "from app.migrations import upgrade_head; upgrade_head()"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
