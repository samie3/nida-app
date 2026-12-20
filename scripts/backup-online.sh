#!/usr/bin/env bash
# Copy the ONLINE database (Render free Postgres, Neon, Supabase...) to this PC, into ./backups/.
#
#   bash scripts/backup-online.sh                 # uses ONLINE_DATABASE_URL from .env
#   ONLINE_DATABASE_URL=postgresql://... bash scripts/backup-online.sh
#
# Runs by itself once a day while this PC's Nida is running (docker compose service "online-backup").
# ONLINE_DATABASE_URL = the database's *External* connection URL (Render: database page > Connect >
# External). Keeps the last BACKUP_KEEP_DAYS days (default 30). Restore into a new database with
# scripts/migrate-db.sh FILE NEW_URL.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/lib-pg.sh

envval() { [ -f .env ] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/^"//; s/"$//'; }
URL="${ONLINE_DATABASE_URL:-$(envval ONLINE_DATABASE_URL || true)}"
[ -n "$URL" ] || { echo "Set ONLINE_DATABASE_URL in .env (the online database's External URL)" >&2; exit 2; }
URL="$(with_ssl "$(plain_url "$URL")")"
OUT="${BACKUP_DIR:-backups}"
keep="${BACKUP_KEEP_DAYS:-30}"
mkdir -p "$OUT"; chmod 700 "$OUT" 2>/dev/null || true
file="$OUT/online_db_$(date +%Y-%m-%d_%H%M).dump"

pg pg_dump --dbname="$URL" -Fc --no-owner --no-acl >"$file.part"
[ -s "$file.part" ] || { rm -f "$file.part"; echo "Online backup FAILED: empty dump" >&2; exit 1; }
mv "$file.part" "$file"
find "$OUT" -maxdepth 1 -type f -name 'online_db_*.dump' -mtime +"$keep" -delete
echo "Online backup OK: $file ($(du -h "$file" | cut -f1))"
