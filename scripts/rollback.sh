#!/bin/sh
# Rolls back to the previous image tag and restarts with the same verified settings.
set -eu
PREVIOUS_IMAGE_TAG="${PREVIOUS_IMAGE_TAG:-${1:?usage: rollback.sh <previous image tag>}}"
CONTAINER_NAME="${CONTAINER_NAME:-concrete-pour-platform}"
HOST_PORT="${PORT:-8000}"
DATA_DIR="${DATA_DIR:-/srv/concrete-pour-data}"
[ -n "${AUTH_SECRET:-}" ] || { echo "AUTH_SECRET is required" >&2; exit 2; }
[ -n "${DATA_ENCRYPTION_KEY:-}" ] || { echo "DATA_ENCRYPTION_KEY is required" >&2; exit 2; }
docker image inspect "$PREVIOUS_IMAGE_TAG" >/dev/null 2>&1 || { echo "image not found: $PREVIOUS_IMAGE_TAG" >&2; exit 2; }
docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER_NAME" -p "${HOST_PORT}:8000" -v "${DATA_DIR}:/data" \
  -e DATA_DIR=/data -e "AUTH_SECRET=${AUTH_SECRET}" -e "DATA_ENCRYPTION_KEY=${DATA_ENCRYPTION_KEY}" \
  -e "DATABASE_URL=${DATABASE_URL:-}" -e "TIME_ZONE=${TIME_ZONE:-UTC}" -e "FIRST_ADMIN_EMAIL=${FIRST_ADMIN_EMAIL:-}" \
  -e "SMTP_URL=${SMTP_URL:-}" -e "NOTIFY_WEBHOOK_URL=${NOTIFY_WEBHOOK_URL:-}" -e "NOTIFY_WEBHOOK_SECRET=${NOTIFY_WEBHOOK_SECRET:-}" \
  "$PREVIOUS_IMAGE_TAG" >/dev/null
i=0
while [ "$i" -lt 60 ]; do
  if HEALTH_URL="http://127.0.0.1:${HOST_PORT}/health" sh "$(dirname "$0")/healthcheck.sh" >/dev/null 2>&1; then
    echo "rolled back to ${PREVIOUS_IMAGE_TAG}"
    exit 0
  fi
  i=$((i + 1)); sleep 1
done
echo "rolled back image did not become healthy" >&2
exit 1
