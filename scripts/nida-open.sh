#!/usr/bin/env bash
# Open Nida: the copy on this PC when it is running, otherwise the online copy (waking it if asleep).
#
#   bash scripts/nida-open.sh            # reads NIDA_HOME_URL / ONLINE_URL from .env
#   NIDA_HOME_URL=http://localhost:3000 ONLINE_URL=https://nida-xxxx.onrender.com bash scripts/nida-open.sh
#   bash scripts/nida-open.sh --print    # only print the address that works (no browser)
set -uo pipefail
cd "$(dirname "$0")/.."

envval() { [ -f .env ] && grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/^"//; s/"$//'; }
HOME_URL="${NIDA_HOME_URL:-$(envval NIDA_HOME_URL)}"; HOME_URL="${HOME_URL:-http://localhost:3000}"
ONLINE="${ONLINE_URL:-$(envval ONLINE_URL)}"
HOME_URL="${HOME_URL%/}"; ONLINE="${ONLINE%/}"

up() { curl -fsS -o /dev/null --max-time "$2" "$1/ar/health"; }

pick=""
if up "$HOME_URL" 3; then
  pick="$HOME_URL"
elif [ -n "$ONLINE" ]; then
  echo "This PC's copy is not running. Opening the online copy (it can take a minute to wake up)..." >&2
  for _ in 1 2 3 4 5 6; do up "$ONLINE" 20 && { pick="$ONLINE"; break; }; done
fi
if [ -z "$pick" ]; then
  echo "Neither copy answers. Start this PC's copy with: docker compose up -d" >&2
  exit 1
fi
[ "${1:-}" = "--print" ] && { echo "$pick"; exit 0; }
url="$pick/ar"
if command -v xdg-open >/dev/null; then xdg-open "$url" >/dev/null 2>&1 &
elif command -v open >/dev/null; then open "$url"
else echo "$url"; fi
