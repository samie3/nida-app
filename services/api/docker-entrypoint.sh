#!/bin/sh
# API container start: wait for Postgres, apply database migrations, then run the command (uvicorn).
# RUN_MIGRATIONS=false skips the migration step (e.g. a second API copy; only one copy should migrate).
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ] && [ "$#" -gt 0 ] && [ "$1" = "uvicorn" ]; then
  tries=0
  until alembic upgrade head; do
    tries=$((tries + 1))
    if [ "$tries" -ge "${MIGRATION_RETRIES:-30}" ]; then
      echo "Database migrations failed after $tries tries. Is the db service healthy? (docker compose logs db)" >&2
      exit 1
    fi
    echo "Database not ready yet (try $tries). Retrying in 2 seconds..." >&2
    sleep 2
  done
fi
exec "$@"
