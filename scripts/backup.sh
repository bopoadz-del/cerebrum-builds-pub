#!/bin/sh
# Take one backup of the SQLite deployment and prune old copies.
set -eu
python - <<'PY'
from app import backup
path = backup.create_backup()
removed = backup.prune_backups()
print(f"backup: {path}")
print(f"pruned: {len(removed)}")
PY
