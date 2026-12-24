#!/bin/sh
# Build the Handy image and run it with the required deploy settings and a
# mounted data folder, checking the health route after boot.
# Required environment (no secrets are written in this script):
#   HANDY_SECRET_KEY, PLATFORM_TAX_RATE, PLATFORM_RATE_PLATFORM_FEE,
#   HANDY_EMAIL_FROM, SMTP_URL, SMTP_PASS
# Optional: HANDY_TIMEZONE (default Asia/Dubai), HANDY_PORT (default 8000),
#           HANDY_DATA_HOST_DIR (default ./handy-data), PLATFORM_COUNTRY (AE),
#           PLATFORM_CURRENCY (AED).
set -eu

: "${HANDY_SECRET_KEY:?HANDY_SECRET_KEY must be set in the deploy environment}"
: "${PLATFORM_TAX_RATE:?PLATFORM_TAX_RATE must be set (fraction, e.g. 0.05 for 5%)}"
: "${PLATFORM_RATE_PLATFORM_FEE:?PLATFORM_RATE_PLATFORM_FEE must be set (fraction, e.g. 0.05 for 5%)}"
: "${HANDY_EMAIL_FROM:?HANDY_EMAIL_FROM must be set}"
: "${SMTP_URL:?SMTP_URL must be set}"
: "${SMTP_PASS:?SMTP_PASS must be set}"

PORT="${HANDY_PORT:-8000}"
DATA_DIR="${HANDY_DATA_HOST_DIR:-./handy-data}"
IMAGE="${HANDY_IMAGE:-handy:local}"
NAME="${HANDY_CONTAINER:-handy_pilot}"
TIMEZONE="${HANDY_TIMEZONE:-Asia/Dubai}"
COUNTRY="${PLATFORM_COUNTRY:-AE}"
CURRENCY="${PLATFORM_CURRENCY:-AED}"

mkdir -p "$DATA_DIR"

docker build -t "$IMAGE" .
docker rm -f "$NAME" >/dev/null 2>&1 || true
CONTAINER_ID=$(docker run -d --name "$NAME" \
  -p "${PORT}:8000" \
  -v "$(CDPATH= cd -- "$DATA_DIR" && pwd):/data" \
  -e HANDY_DATA_DIR=/data \
  -e HANDY_TIMEZONE="$TIMEZONE" \
  -e HANDY_SECRET_KEY="$HANDY_SECRET_KEY" \
  -e HANDY_EMAIL_FROM="$HANDY_EMAIL_FROM" \
  -e SMTP_URL="$SMTP_URL" \
  -e SMTP_PASS="$SMTP_PASS" \
  -e PLATFORM_COUNTRY="$COUNTRY" \
  -e PLATFORM_CURRENCY="$CURRENCY" \
  -e PLATFORM_TAX_RATE="$PLATFORM_TAX_RATE" \
  -e PLATFORM_RATE_PLATFORM_FEE="$PLATFORM_RATE_PLATFORM_FEE" \
  "$IMAGE")
echo "Started Handy container $CONTAINER_ID as $NAME on port $PORT"

ATTEMPT=0
while [ "$ATTEMPT" -lt 30 ]; do
  ATTEMPT=$((ATTEMPT + 1))
  if python - "$PORT" <<'PY' >/dev/null 2>&1
import sys, urllib.request
port = sys.argv[1]
with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
    sys.exit(0 if resp.status == 200 else 1)
PY
  then
    echo "Handy health route is answering on port $PORT"
    exit 0
  fi
  sleep 1
done

echo "Handy did not become healthy in time" >&2
docker logs "$NAME" >&2 || true
exit 1
