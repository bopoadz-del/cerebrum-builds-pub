#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

python3 scripts/check_env.py
export DATA_DIR="${DATA_DIR:-/data}"
mkdir -p "$DATA_DIR"
exec uvicorn app.main:app --host 0.0.0.0 --port "${APP_PORT:-8000}"
