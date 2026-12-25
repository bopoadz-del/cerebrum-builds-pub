#!/bin/sh
set -eu

if [ -z "${DATA_DIR:-}" ]; then
    echo "Fleet101: DATA_DIR is not set; set it to the persistent data folder" >&2
    exit 1
fi
mkdir -p "$DATA_DIR"

if [ -z "${AUTH_SECRET:-}" ]; then
    echo "Fleet101: AUTH_SECRET is not set; provide a random secret of at least 32 characters from the deploy environment" >&2
    exit 1
fi

if [ -z "${FLEET101_FIRST_ADMIN_EMAIL:-}" ]; then
    echo "Fleet101: WARNING FLEET101_FIRST_ADMIN_EMAIL is not set; the product boots with no owner and first-owner registration is closed." >&2
fi

exec "$@"
