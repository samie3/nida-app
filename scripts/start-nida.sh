#!/usr/bin/env bash
# Start Nida on this computer (macOS / Linux) and open it in the browser. Safe to run any time.
#
#   bash scripts/start-nida.sh                  # start (first time: makes .env and builds, 5-10 minutes)
#   bash scripts/start-nida.sh --no-browser     # start without opening the browser
#   bash scripts/start-nida.sh --autostart      # also start Nida by itself when you log in
#   bash scripts/start-nida.sh --no-autostart   # stop starting by itself at login
#   bash scripts/start-nida.sh --online https://nida-xxxx.onrender.com   # first run: link the online copy
#
# What it does: checks Docker is running (starts Docker Desktop on a Mac), creates .env with fresh
# secrets if there is none (scripts/gen-env.sh), runs `docker compose up -d`, waits until the website
# answers, then opens it. Windows twin: scripts/start-nida.cmd (double-click).
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
browser=1 autostart="" online=""
while [ $# -gt 0 ]; do
  case "$1" in
    --no-browser) browser=0; shift ;;
    --autostart) autostart=on; shift ;;
    --no-autostart) autostart=off; shift ;;
    --online) online="${2:?--online needs the online copy address}"; shift 2 ;;
    --online=*) online="${1#*=}"; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
say() { printf '\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# ---- start at login (optional) ----------------------------------------------------------------
LABEL=sa.nida.start
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DESKTOP="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/nida.desktop"
if [ "$autostart" = on ]; then
  if [ "$(uname)" = Darwin ]; then
    mkdir -p "$(dirname "$PLIST")"
    cat >"$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$ROOT/scripts/start-nida.sh</string><string>--no-browser</string></array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>/tmp/nida-start.log</string>
  <key>StandardErrorPath</key><string>/tmp/nida-start.log</string>
</dict></plist>
PL
    launchctl unload "$PLIST" >/dev/null 2>&1; launchctl load "$PLIST" >/dev/null 2>&1
  else
    mkdir -p "$(dirname "$DESKTOP")"
    cat >"$DESKTOP" <<DT
[Desktop Entry]
Type=Application
Name=Nida
Comment=Start Nida in the background
Exec=/bin/bash "$ROOT/scripts/start-nida.sh" --no-browser
X-GNOME-Autostart-enabled=true
Terminal=false
DT
  fi
  say "Nida will start by itself when you log in."
elif [ "$autostart" = off ]; then
  [ -f "$PLIST" ] && { launchctl unload "$PLIST" >/dev/null 2>&1; rm -f "$PLIST"; }
  rm -f "$DESKTOP"
  say "Nida no longer starts by itself at login."
  exit 0
fi

# ---- Docker -----------------------------------------------------------------------------------
command -v docker >/dev/null 2>&1 || fail "Docker is not installed. Install Docker Desktop (Mac) or Docker Engine (Linux), then run this again."
if ! docker info >/dev/null 2>&1; then
  if [ "$(uname)" = Darwin ]; then
    say "Starting Docker Desktop..."
    open -ga Docker 2>/dev/null || open -a Docker
  elif command -v systemctl >/dev/null 2>&1; then
    say "Starting Docker..."
    sudo systemctl start docker 2>/dev/null || systemctl --user start docker-desktop 2>/dev/null || true
  fi
  for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
  docker info >/dev/null 2>&1 || fail "Docker is not running. Open Docker Desktop, wait until it says it is running, then run this again."
fi

# ---- settings file ----------------------------------------------------------------------------
if [ ! -f .env ]; then
  say "First start: creating the settings file (.env) with new secrets."
  if [ -n "$online" ]; then bash scripts/gen-env.sh --online "$online" || exit 1
  else bash scripts/gen-env.sh || exit 1; fi
fi
envval() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/^"//; s/"$//'; }
HOME_URL="$(envval NIDA_HOME_URL)"; HOME_URL="${HOME_URL:-http://localhost:3000}"; HOME_URL="${HOME_URL%/}"

# ---- start --------------------------------------------------------------------------------------
say "Starting Nida (the first start builds it and takes 5-10 minutes)..."
docker compose up -d || fail "Nida could not start. Send the text above to whoever helps you."

printf 'Waiting for Nida to answer'
ok=0
for _ in $(seq 1 300); do
  if curl -fsS -o /dev/null --max-time 3 "$HOME_URL/ar/health" 2>/dev/null; then ok=1; break; fi
  printf '.'; sleep 2
done
echo
[ "$ok" = 1 ] || fail "Nida is not answering yet. Check with: docker compose ps   (then run this again)."
say "Nida is running: $HOME_URL"

if [ "$browser" = 1 ]; then
  url="$HOME_URL/ar"
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1 &
  elif command -v open >/dev/null 2>&1; then open "$url"
  else echo "Open $url in your browser."; fi
fi
