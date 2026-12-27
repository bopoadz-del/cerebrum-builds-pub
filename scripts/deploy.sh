#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

python scripts/check_env.py

IMAGE="${CON101_IMAGE:-con101:latest}"
DATA_DIR="${DATA_DIR:-$ROOT/data}"
mkdir -p "$DATA_DIR"
DATA_DIR_ABS=$(CDPATH= cd -- "$DATA_DIR" && pwd)

docker build -t "$IMAGE" .

set -- docker run --rm -p "${PORT:-8000}:8000" -e DATA_DIR=/data -v "$DATA_DIR_ABS:/data"
for name in \
  AUTH_SECRET TIME_ZONE PUBLIC_BASE_URL PLATFORM_ADMIN_EMAIL NOTIFY_CHANNEL \
  SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASS DEFAULT_FROM_EMAIL SMTP_URL \
  CHAT_TIMEOUT_SECONDS EMAIL_PROVIDER SENDGRID_API_KEY AWS_REGION; do
  eval "value=\${$name:-}"
  if [ -n "$value" ]; then
    set -- "$@" -e "$name=$value"
  fi
done
set -- "$@" "$IMAGE"
exec "$@"
