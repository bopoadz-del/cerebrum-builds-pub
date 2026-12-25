#!/bin/sh
# Deploy the Building Maintenance Platform: check settings, build the image,
# and start the container with DATA_DIR mounted. Usage: scripts/deploy.sh
set -eu

die() { echo "deploy.sh: $*" >&2; exit 1; }

: "${AUTH_SECRET:?AUTH_SECRET is required (32 random characters or more)}"
if [ "$(printf '%s' "$AUTH_SECRET" | wc -c)" -lt 32 ]; then
  die "AUTH_SECRET must be 32 random characters or more"
fi
: "${FIRST_ADMIN_EMAIL:?FIRST_ADMIN_EMAIL is required to name the first administrator}"
: "${FIRST_ADMIN_PASSWORD:?FIRST_ADMIN_PASSWORD is required to name the first administrator}"
: "${FIRST_ADMIN_NAME:?FIRST_ADMIN_NAME is required to name the first administrator}"
: "${PLATFORM_TAX_RATE:?PLATFORM_TAX_RATE is required (for example 0.05)}"

DATA_DIR="${DATA_DIR:-./data}"
PORT="${PORT:-8000}"
IMAGE="${IMAGE:-building-maintenance-platform:latest}"
CONTAINER="${CONTAINER:-building-maintenance-platform}"
mkdir -p "$DATA_DIR"

command -v docker >/dev/null 2>&1 || die "docker is required"
docker build -t "$IMAGE" .
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
exec docker run -d \
  --name "$CONTAINER" \
  --restart unless-stopped \
  -p "${PORT}:8000" \
  -v "$(CDPATH= cd -- "$DATA_DIR" && pwd):/app/data" \
  --env-file "${ENV_FILE:-.env}" \
  "$IMAGE"
