#!/bin/sh
# Backs up DATA_DIR and the SQLite or PostgreSQL database with timestamped archives and sha256 manifests.
set -eu
DATA_DIR="${DATA_DIR:?DATA_DIR is required}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/concrete-pour-platform}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
ARCHIVE="${BACKUP_DIR}/concrete-pour-${STAMP}.tar.gz"
MANIFEST="${ARCHIVE}.sha256"
# Stop nothing; SQLite WAL files are included with the database file.
tar -C "$(dirname "$DATA_DIR")" -czf "$ARCHIVE" "$(basename "$DATA_DIR")"
sha256sum "$ARCHIVE" > "$MANIFEST"
if [ -n "${DATABASE_URL:-}" ] && case "$DATABASE_URL" in postgres*) true ;; *) false ;; esac; then
  PG_FILE="${BACKUP_DIR}/postgres-${STAMP}.dump"
  pg_dump --format=custom --no-owner --file="$PG_FILE" "$DATABASE_URL"
  sha256sum "$PG_FILE" >> "$MANIFEST"
fi
echo "$ARCHIVE"
echo "$MANIFEST"
