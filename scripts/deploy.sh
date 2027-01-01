#!/bin/sh
# Deploy HireDesk: check the settings it needs, build the image, start it with its data volume,
# and wait until its health route says it is healthy.
set -eu

HERE=$(cd "$(dirname "$0")/.." && pwd)
cd "$HERE"

fail() { echo "deploy: $*" >&2; exit 1; }

: "${DATA_DIR:?deploy: DATA_DIR must be set to the folder the product keeps its store in}"
: "${AUTH_SECRET:?deploy: AUTH_SECRET must be set (32 random characters or more)}"
[ "${#AUTH_SECRET}" -ge 32 ] || fail "AUTH_SECRET must be 32 characters or more"

[ -n "${INSTALL_ADMIN_EMAIL:-}" ] || fail "INSTALL_ADMIN_EMAIL must name the first administrator"
[ -n "${INSTALL_ADMIN_SETUP_CODE:-}" ] || fail "INSTALL_ADMIN_SETUP_CODE must hold the one-time setup code"
[ "${#INSTALL_ADMIN_SETUP_CODE}" -ge 16 ] || fail "INSTALL_ADMIN_SETUP_CODE must be long and random (16 characters or more)"

: "${PLATFORM_BASE_URL:?deploy: PLATFORM_BASE_URL must be the product's own address, used in message links}"
: "${MAIL_FROM:?deploy: MAIL_FROM must be the address the product writes from}"

command -v docker >/dev/null 2>&1 || fail "docker is needed to deploy"

PORT="${PORT:-8000}"
export PORT DATA_DIR

mkdir -p "$DATA_DIR"

docker compose -f docker-compose.yml build || fail "the image did not build"
docker compose -f docker-compose.yml up -d || fail "the product did not start"

TRIES=0
until [ "$TRIES" -ge 60 ]; do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    echo "deploy: HireDesk is healthy on port ${PORT}"
    exit 0
  fi
  TRIES=$((TRIES + 1))
  sleep 2
done

docker compose -f docker-compose.yml logs --tail 50 || true
fail "the health route did not answer healthy in time"
