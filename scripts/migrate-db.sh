#!/usr/bin/env bash
# Move Nida's data to another database: dump the old one, restore it into the new one, check the
# counts, and point the settings at the new one.
#
#   bash scripts/migrate-db.sh OLD NEW [--set-online] [--force]
#
#   OLD  postgresql://... (External URL) | local | a .dump file from backups/
#   NEW  postgresql://... (External URL) | local
#   --set-online  NEW is the new online database: write it to .env as ONLINE_DATABASE_URL and, when
#                 RENDER_API_KEY + RENDER_SERVICE_ID are set, also set DATABASE_URL on Render and redeploy.
#   --force       NEW already has data: replace it.
#
# Examples
#   Render's free database is about to expire, move to Neon:
#     bash scripts/migrate-db.sh "$OLD_RENDER_EXTERNAL_URL" "$NEON_URL" --set-online
#   First copy before turning sync on (online data wins, this PC's database is replaced):
#     bash scripts/migrate-db.sh "$ONLINE_DATABASE_URL" local --force
#   Restore last night's online backup into a new database:
#     bash scripts/migrate-db.sh backups/online_db_2027-01-10_0300.dump "$NEW_URL" --set-online
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/lib-pg.sh

envval() { [ -f .env ] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/^"//; s/"$//'; }
die() { echo "migrate-db: $*" >&2; exit 1; }

[ $# -ge 2 ] || { sed -n '2,21p' "$0"; exit 2; }
OLD="$1"; NEW="$2"; shift 2
SET_ONLINE=0; FORCE=0
for a in "$@"; do
  case "$a" in --set-online) SET_ONLINE=1 ;; --force) FORCE=1 ;; *) die "unknown option $a" ;; esac
done
[ "$OLD" != "$NEW" ] || die "OLD and NEW are the same"
[ "$NEW" = local ] && [ "$SET_ONLINE" = 1 ] && die "--set-online needs an online NEW database"

sql() {  # sql TARGET "query"  -> prints the first value
  if [ "$1" = local ]; then
    compose_db "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"$2\""
  else
    pg psql "$(with_ssl "$(plain_url "$1")")" -tAc "$2"
  fi
}
count() {  # rows in a table, or -1 when the table does not exist (an empty database)
  local e; e="$(sql "$1" "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tablename='$2'" | tr -d '[:space:]')" || return 1
  [ "$e" = 1 ] || { echo -1; return 0; }
  sql "$1" "SELECT count(*) FROM public.$2" | tr -d '[:space:]'
}

mkdir -p backups; chmod 700 backups 2>/dev/null || true
stamp="$(date +%Y-%m-%d_%H%M)"

# 1) Dump OLD.
if [ -f "$OLD" ]; then
  dump="$OLD"; echo "1/4 Using the backup file $dump"
else
  dump="backups/migrate_${stamp}.dump"
  echo "1/4 Copying the old database to $dump ..."
  if [ "$OLD" = local ]; then
    compose_db 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-acl' >"$dump"
  else
    pg pg_dump --dbname="$(with_ssl "$(plain_url "$OLD")")" -Fc --no-owner --no-acl >"$dump"
  fi
  [ -s "$dump" ] || die "the dump is empty; check the OLD address"
fi

# 2) Make sure NEW is safe to fill.
echo "2/4 Checking the new database ..."
have="$(count "$NEW" orgs)" || die "cannot connect to the new database"
if [ "${have:--1}" -gt 0 ] && [ "$FORCE" != 1 ]; then
  die "the new database already has $have companies. Add --force to replace them."
fi
sql "$NEW" "CREATE EXTENSION IF NOT EXISTS vector" >/dev/null || echo "   (could not add pgvector; the restore adds it if allowed)"

# 3) Restore.
echo "3/4 Restoring into the new database ..."
if [ "$NEW" = local ]; then
  docker compose stop web api jobs voice-worker >/dev/null 2>&1 || true
  compose_db 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-acl' <"$dump" \
    || echo "   (pg_restore reported warnings; checking the result)"
  docker compose up -d >/dev/null
else
  pg pg_restore --dbname="$(with_ssl "$(plain_url "$NEW")")" --clean --if-exists --no-owner --no-acl <"$dump" \
    || echo "   (pg_restore reported warnings; checking the result)"
fi

# 4) Check.
echo "4/4 Checking the copy ..."
ok=1
for t in orgs users contacts calls campaigns; do
  n="$(count "$NEW" "$t")"
  if [ -f "$OLD" ]; then
    echo "   $t: $n"
  else
    o="$(count "$OLD" "$t")"; echo "   $t: old $o, new $n"
    [ "$o" = "$n" ] || ok=0
  fi
done
[ "$ok" = 1 ] || die "the counts differ; the old database is untouched, try again"

if [ "$SET_ONLINE" = 1 ]; then
  if [ -f .env ] && grep -q '^ONLINE_DATABASE_URL=' .env; then
    tmp="$(mktemp)"; grep -v '^ONLINE_DATABASE_URL=' .env >"$tmp"; cat "$tmp" >.env; rm -f "$tmp"
  fi
  echo "ONLINE_DATABASE_URL=$NEW" >>.env
  echo "   .env: ONLINE_DATABASE_URL updated (daily online backups now read the new database)"
  KEY="${RENDER_API_KEY:-$(envval RENDER_API_KEY || true)}"; SVC="${RENDER_SERVICE_ID:-$(envval RENDER_SERVICE_ID || true)}"
  if [ -n "$KEY" ] && [ -n "$SVC" ]; then
    body="$(printf '{"value":"%s"}' "$(with_ssl "$(plain_url "$NEW")")")"
    curl -fsS -X PUT "https://api.render.com/v1/services/$SVC/env-vars/DATABASE_URL" \
      -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d "$body" >/dev/null \
      && curl -fsS -X POST "https://api.render.com/v1/services/$SVC/deploys" \
        -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d '{}' >/dev/null \
      && echo "   Render: DATABASE_URL set and a new deploy started" \
      || echo "   Render: could not update it automatically; do it by hand (below)"
  fi
  echo
  echo "On Render (if not done above): service 'nida' > Environment > DATABASE_URL = the new URL"
  echo "(with ?sslmode=require), Save, then Manual Deploy. Keep the old database until Nida works."
fi
echo "Done."
