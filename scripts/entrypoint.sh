#!/bin/sh
# Container entrypoint: validate required settings, create DATA_DIR, start the
# command given by CMD (uvicorn for app.main:app).
set -eu

if [ -z "${AUTH_SECRET:-}" ]; then
  echo "AUTH_SECRET is required and has no default; set it in the deploy environment" >&2
  exit 1
fi
if [ "$(printf '%s' "$AUTH_SECRET" | wc -c)" -lt 32 ]; then
  echo "AUTH_SECRET must be 32 random characters or more" >&2
  exit 1
fi

DATA_DIR="${DATA_DIR:-/app/data}"
export DATA_DIR
mkdir -p "$DATA_DIR"

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export PYTHONPATH="$ROOT:$ROOT/vendor/blocks/database:$ROOT/vendor/blocks/user_auth:$ROOT/vendor/blocks/multi_tenant_rbac:$ROOT/vendor/blocks/audit:$ROOT/vendor/blocks/audit_chain${PYTHONPATH:+:$PYTHONPATH}"

if [ -f "$ROOT/alembic.ini" ]; then
  echo "[entrypoint] alembic upgrade head"
  (cd "$ROOT" && python -m alembic upgrade head)
else
  echo "[entrypoint] no alembic.ini — schema is created by the product at boot"
fi

echo "[entrypoint] starting: $*"
exec "$@"
