#!/bin/sh
set -u

# Do not contend with the web entrypoint while it applies inventory migrations.
until python manage.py migrate --check --noinput; do
    echo "Waiting for database migrations before expiring carts..." >&2
    sleep 5
done

# Retry transient database/startup failures on the next sweep. Each command uses
# row locks, so retries and overlapping workers cannot return tickets twice.
while :; do
    python manage.py expire_carts || echo "Cart expiry failed; retrying in 60 seconds." >&2
    sleep 60 &
    wait $!
done
