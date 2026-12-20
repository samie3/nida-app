#!/bin/sh
# Runs inside the "online-backup" container (docker-compose.yml): one online backup a day while this
# PC is on. Checks every hour; a backup newer than 20 hours counts as today's. Nothing to do when
# ONLINE_DATABASE_URL is empty.
set -u
while true; do
  if [ -n "${ONLINE_DATABASE_URL:-}" ]; then
    recent="$(find /backups -maxdepth 1 -name 'online_db_*.dump' -mmin -1200 2>/dev/null | head -1)"
    if [ -z "$recent" ]; then
      url="$(echo "$ONLINE_DATABASE_URL" | sed -E 's#^postgres(ql)?(\+[a-z0-9]+)?://#postgresql://#')"
      case "$url" in *sslmode=*) ;; *\?*) url="$url&sslmode=require" ;; *) url="$url?sslmode=require" ;; esac
      f="/backups/online_db_$(date +%Y-%m-%d_%H%M).dump"
      if pg_dump --dbname="$url" -Fc --no-owner --no-acl >"$f.part" 2>/tmp/err && [ -s "$f.part" ]; then
        mv "$f.part" "$f"; echo "online backup OK: $f"
        find /backups -maxdepth 1 -name 'online_db_*.dump' -mtime +"${BACKUP_KEEP_DAYS:-30}" -delete
      else
        rm -f "$f.part"; echo "online backup failed (will retry in an hour): $(tail -1 /tmp/err)" >&2
      fi
    fi
  fi
  sleep 3600
done
