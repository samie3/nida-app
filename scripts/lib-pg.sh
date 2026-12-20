# Shared helpers for backup-online.sh and migrate-db.sh (sourced, not run).
# Runs pg_dump / pg_restore / psql from this machine when they are installed (version 16 or newer),
# otherwise from the official postgres:17 Docker image, so nothing extra has to be installed.

PG_IMAGE="${PG_IMAGE:-postgres:17-alpine}"

# Render and Neon need an encrypted connection from outside their network.
with_ssl() {
  case "$1" in
    *sslmode=*) echo "$1" ;;
    *localhost*|*127.0.0.1*|*@db:*|*@db/*) echo "$1" ;;
    *\?*) echo "$1&sslmode=require" ;;
    *) echo "$1?sslmode=require" ;;
  esac
}

# The app's own form (postgresql+psycopg://) is not understood by the PostgreSQL tools.
plain_url() { echo "$1" | sed -E 's#^postgres(ql)?(\+[a-z0-9]+)?://#postgresql://#'; }

pg() {  # pg <tool> [args...]   (stdin/stdout pass through)
  local tool="$1"; shift
  if command -v "$tool" >/dev/null 2>&1 && [ "$("$tool" --version | grep -oE '[0-9]+' | head -1)" -ge 16 ]; then
    "$tool" "$@"
  elif command -v docker >/dev/null 2>&1; then
    docker run --rm -i --network host "$PG_IMAGE" "$tool" "$@"
  else
    echo "Need PostgreSQL tools 16+ or Docker to run $tool" >&2; return 1
  fi
}

compose_db() {  # run a tool inside this PC's database container (docker compose service "db")
  docker compose exec -T db sh -c "$*"
}
