#!/bin/sh
# Valid deployment script: checks the required environment, builds and starts the compose stack,
# waits with a time limit for /health to report healthy, and exits non-zero otherwise.
set -eu
cd "$(dirname "$0")/.."

if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
fi

: "${DATA_DIR:?DATA_DIR must be set (for example /data in the container)}"
: "${AUTH_SECRET:?AUTH_SECRET must be set from the deploy environment (at least 32 random characters)}"
if [ -z "${FLEET101_FIRST_ADMIN_EMAIL:-}" ]; then
    echo "WARNING: FLEET101_FIRST_ADMIN_EMAIL is not set; the product will boot with no owner until it is set." >&2
fi

docker compose build
docker compose up -d

i=0
while [ "$i" -lt 60 ]; do
    if ./scripts/healthcheck.sh >/dev/null 2>&1; then
        echo "Fleet101 is healthy."
        exit 0
    fi
    sleep 2
    i=$((i + 1))
done

echo "Fleet101 did not report healthy within the time limit." >&2
docker compose logs --tail=100 >&2 || true
exit 1
