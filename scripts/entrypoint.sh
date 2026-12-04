#!/bin/sh
# Migrate the database app.db resolved (DATABASE_URL or STORAGE_PATH) and then
# serve. A failed migration refuses boot. The Alembic CLI alone would read the
# static alembic.ini URL, so the migration runs through app.migrations, which
# injects the live database URL.
set -eu
python3 -c "from app.migrations import upgrade_head; upgrade_head()"
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
