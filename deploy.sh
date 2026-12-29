#!/bin/sh
# Build and start CON101, then wait until its health route answers.
set -eu

require_setting() {
  name="$1"
  eval "value=\${$name:-}"
  if [ -z "$value" ]; then
    echo "deploy.sh: $name is required" >&2
    exit 1
  fi
}

require_setting AUTH_SECRET
if [ "${#AUTH_SECRET}" -lt 32 ]; then
  echo "deploy.sh: AUTH_SECRET must be at least 32 characters" >&2
  exit 1
fi

if [ -z "${FIRST_ADMIN_EMAIL:-}" ]; then
  echo "deploy.sh: FIRST_ADMIN_EMAIL is required to name the first administrator" >&2
  exit 1
fi
if [ -z "${FIRST_ADMIN_SETUP_CODE:-}" ]; then
  echo "deploy.sh: FIRST_ADMIN_SETUP_CODE is required (set a long random code)" >&2
  exit 1
fi
if [ "${#FIRST_ADMIN_SETUP_CODE}" -lt 16 ]; then
  echo "deploy.sh: FIRST_ADMIN_SETUP_CODE must be a long random code of at least 16 characters" >&2
  exit 1
fi

PORT="${CON101_PORT:-8000}"
URL="${PUBLIC_BASE_URL:-http://localhost:${PORT}}"

docker compose build
docker compose up -d

i=0
while [ "$i" -lt 60 ]; do
  if command -v curl >/dev/null 2>&1; then
    if curl -fsS "$URL/health" >/dev/null 2>&1; then
      echo "CON101 is healthy at $URL"
      exit 0
    fi
  elif command -v wget >/dev/null 2>&1; then
    if wget -qO- "$URL/health" >/dev/null 2>&1; then
      echo "CON101 is healthy at $URL"
      exit 0
    fi
  fi
  i=$((i + 1))
  sleep 2
done

echo "deploy.sh: CON101 did not become healthy in time" >&2
exit 1
