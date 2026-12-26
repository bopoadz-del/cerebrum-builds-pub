#!/bin/sh
# Restores a verified backup into an empty DATA_DIR and database, checks digests and verifies the audit chain.
set -eu
DATA_DIR="${DATA_DIR:?DATA_DIR is required}"
ARCHIVE="${1:?usage: restore.sh <backup archive>}"
MANIFEST="${2:-${ARCHIVE}.sha256}"
[ -f "$ARCHIVE" ] || { echo "archive not found: $ARCHIVE" >&2; exit 2; }
[ -f "$MANIFEST" ] || { echo "manifest not found: $MANIFEST" >&2; exit 2; }
sha256sum -c "$MANIFEST" | grep -F "$(basename "$ARCHIVE")" >/dev/null
if [ -d "$DATA_DIR" ] && [ -n "$(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
  echo "DATA_DIR must be empty before restore: $DATA_DIR" >&2
  exit 3
fi
mkdir -p "$DATA_DIR"
tar -C "$(dirname "$DATA_DIR")" -xzf "$ARCHIVE"
if [ -n "${DATABASE_URL:-}" ] && case "$DATABASE_URL" in postgres*) true ;; *) false ;; esac; then
  PG_FILE="$(dirname "$ARCHIVE")/postgres-$(basename "$ARCHIVE" .tar.gz | sed 's/^concrete-pour-//').dump"
  [ -f "$PG_FILE" ] || { echo "PostgreSQL dump not found: $PG_FILE" >&2; exit 4; }
  pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL" "$PG_FILE"
fi
DATA_DIR="$DATA_DIR" python3 - <<'PY'
import os, sys
os.environ.setdefault("DATA_DIR", os.environ["DATA_DIR"])
from app.store import store, reset_store
from app.audit import query
reset_store()
st = store()
if not st.health().get("healthy"):
    print("restored database is not reachable", file=sys.stderr)
    sys.exit(5)
projects = st.read("projects")
tenants = sorted({p["customer_id"] for p in projects if p.get("customer_id")})
for tenant in tenants:
    proof = query(tenant, limit=1, verify=True)
    if proof.get("verified") is not True:
        print(f"audit chain failed for {tenant}: {proof.get('violations')}", file=sys.stderr)
        sys.exit(6)
print("restore verified")
PY
