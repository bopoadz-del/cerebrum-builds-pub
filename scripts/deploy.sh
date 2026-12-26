#!/bin/sh
# Builds and starts the product image, verifies required settings, waits for /health and fails non-zero when unhealthy.
set -eu
IMAGE_TAG="${IMAGE_TAG:-concrete-pour-platform:latest}"
CONTAINER_NAME="${CONTAINER_NAME:-concrete-pour-platform}"
HOST_PORT="${PORT:-8000}"
DATA_DIR="${DATA_DIR:-/srv/concrete-pour-data}"

required_missing=""
for name in AUTH_SECRET DATA_ENCRYPTION_KEY DATA_DIR; do
  eval "value=\${$name:-}"
  [ -n "$value" ] || required_missing="$required_missing $name"
done
if [ -n "$required_missing" ]; then
  echo "missing required settings:$required_missing" >&2
  exit 2
fi
if [ "${#AUTH_SECRET}" -lt 32 ]; then
  echo "AUTH_SECRET must be at least 32 characters" >&2
  exit 2
fi
mkdir -p "$DATA_DIR"
docker build -t "$IMAGE_TAG" .
docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER_NAME" \
  -p "${HOST_PORT}:8000" \
  -v "${DATA_DIR}:/data" \
  -e DATA_DIR=/data \
  -e "AUTH_SECRET=${AUTH_SECRET}" \
  -e "DATA_ENCRYPTION_KEY=${DATA_ENCRYPTION_KEY}" \
  -e "DATABASE_URL=${DATABASE_URL:-}" \
  -e "TIME_ZONE=${TIME_ZONE:-UTC}" \
  -e "FIRST_ADMIN_EMAIL=${FIRST_ADMIN_EMAIL:-}" \
  -e "MAX_UPLOAD_MB=${MAX_UPLOAD_MB:-25}" \
  -e "EMAIL_PROVIDER=${EMAIL_PROVIDER:-}" \
  -e "SMTP_HOST=${SMTP_HOST:-}" -e "SMTP_PORT=${SMTP_PORT:-587}" -e "SMTP_USER=${SMTP_USER:-}" -e "SMTP_PASS=${SMTP_PASS:-}" \
  -e "SMTP_URL=${SMTP_URL:-}" -e "SENDGRID_API_KEY=${SENDGRID_API_KEY:-}" -e "AWS_REGION=${AWS_REGION:-}" \
  -e "DEFAULT_FROM_EMAIL=${DEFAULT_FROM_EMAIL:-}" -e "NOTIFY_WEBHOOK_URL=${NOTIFY_WEBHOOK_URL:-}" -e "NOTIFY_WEBHOOK_SECRET=${NOTIFY_WEBHOOK_SECRET:-}" \
  -e "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}" -e "OPENAI_API_KEY=${OPENAI_API_KEY:-}" -e "GEMINI_API_KEY=${GEMINI_API_KEY:-}" -e "DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY:-}" \
  -e "OPENAI_BASE_URL=${OPENAI_BASE_URL:-}" -e "AI_MODEL=${AI_MODEL:-}" \
  "$IMAGE_TAG" >/dev/null

i=0
while [ "$i" -lt 60 ]; do
  if HEALTH_URL="http://127.0.0.1:${HOST_PORT}/health" sh "$(dirname "$0")/healthcheck.sh" >/dev/null 2>&1; then
    echo "healthy: container ${CONTAINER_NAME} on port ${HOST_PORT}"
    exit 0
  fi
  i=$((i + 1))
  sleep 1
done
echo "container did not become healthy within 60 seconds" >&2
docker logs --tail 80 "$CONTAINER_NAME" >&2 || true
exit 1
