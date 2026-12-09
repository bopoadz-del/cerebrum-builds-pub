#!/bin/sh
# Migrate against the persistent disk, then serve. Failure refuses boot.
set -eu
alembic upgrade head
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
