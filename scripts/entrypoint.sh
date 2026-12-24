#!/bin/sh
# Handy container entrypoint: initialise the SQLite schema under HANDY_DATA_DIR
# and start uvicorn with the app entry app.main:app.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
cd "$ROOT"

python -c "from app.db import init_schema; init_schema()"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${HANDY_PORT:-8000}"
