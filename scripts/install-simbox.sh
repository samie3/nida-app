#!/usr/bin/env bash
# Nida SIM Box: one-command install on Linux (Ubuntu/Debian/Fedora, mini PC or desktop).
#
#   bash scripts/install-simbox.sh <PAIR-CODE> [<NIDA-API-URL>] [--yes]
#
# The pairing code and the exact command come from Nida: Phones -> Connect SIM Box.
# What it does, and prints as a PASS/FAIL checklist at the end:
#   1. Docker (installs it with Docker's official script if missing, asks first unless --yes)
#   2. usb-modeswitch + the USB serial driver for the Quectel EC25 (vendor 2c7c, product 0125)
#   3. finds the modem and its AT / audio ports, runs the AT setup (SIM, operator, VoLTE/IMS,
#      operator profile auto-select, voice over USB, signal) - the same setup runs again inside
#      the SIM Box container at every start
#   4. pairs this box with your Nida account and saves the box token in .env
#   5. builds + starts the SIM Box container (and switches the voice worker to the real phone line)
#   6. waits for the first report and prints the live checklist
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

CODE="" API="" YES=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y) YES=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    http://*|https://*) API="${arg%/}" ;;
    *) CODE="$arg" ;;
  esac
done
API="${API:-http://localhost:3000/api}"

G=$'\e[32m' R=$'\e[31m' Y=$'\e[33m' B=$'\e[1m' N=$'\e[0m'
[ -t 1 ] || { G="" R="" Y="" B="" N=""; }
RESULTS=()
pass() { RESULTS+=("${G}PASS${N}  $1"); echo "${G}✔${N} $1"; }
fail() { RESULTS+=("${R}FAIL${N}  $1${2:+ — $2}"); echo "${R}✘${N} $1${2:+ — $2}"; }
warn() { RESULTS+=("${Y}WAIT${N}  $1${2:+ — $2}"); echo "${Y}…${N} $1${2:+ — $2}"; }
step() { echo; echo "${B}$1${N}"; }
ask() { [ "$YES" = 1 ] && return 0; read -r -p "$1 [Y/n] " a; [ -z "$a" ] || [[ "$a" =~ ^[Yy] ]]; }
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

summary() {
  echo; echo "${B}Nida SIM Box checklist${N}"
  for r in "${RESULTS[@]}"; do echo "  $r"; done
  echo
}
trap summary EXIT

if [ -z "$CODE" ]; then
  read -r -p "Pairing code from Nida (Phones -> Connect SIM Box): " CODE
fi
CODE="$(echo "$CODE" | tr '[:lower:]' '[:upper:]' | tr -cd 'A-Z0-9')"
[ ${#CODE} -eq 8 ] || { fail "Pairing code" "it has 8 letters/digits, e.g. ABCD-2345"; exit 2; }

# ---------------------------------------------------------------- 1. Docker
step "1/6  Docker"
if ! command -v docker >/dev/null 2>&1; then
  if ask "Docker is not installed. Install it now (official get.docker.com script)?"; then
    curl -fsSL https://get.docker.com | $SUDO sh || { fail "Docker" "install failed: see https://docs.docker.com/engine/install/"; exit 1; }
    $SUDO systemctl enable --now docker >/dev/null 2>&1 || true
  else
    fail "Docker" "install it from https://docs.docker.com/engine/install/ and run this again"; exit 1
  fi
fi
DOCKER="docker"
docker info >/dev/null 2>&1 || DOCKER="$SUDO docker"
if $DOCKER info >/dev/null 2>&1 && $DOCKER compose version >/dev/null 2>&1; then
  pass "Docker $($DOCKER version --format '{{.Server.Version}}' 2>/dev/null)"
else
  fail "Docker" "the Docker engine is not running or 'docker compose' is missing (sudo systemctl start docker)"; exit 1
fi

# ---------------------------------------------------------------- 2. USB tools + driver
step "2/6  USB tools and modem driver"
if ! command -v usb_modeswitch >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then $SUDO apt-get install -y -qq usb-modeswitch usb-modeswitch-data >/dev/null 2>&1
  elif command -v dnf >/dev/null 2>&1; then $SUDO dnf install -y -q usb_modeswitch >/dev/null 2>&1
  fi
fi
command -v usb_modeswitch >/dev/null 2>&1 && pass "usb-modeswitch" || warn "usb-modeswitch" "not installed (only needed if the modem shows up as a USB drive)"
$SUDO modprobe option >/dev/null 2>&1 || true
# ModemManager (Ubuntu desktop) grabs modem ports and breaks calls: tell it to leave Quectel alone.
if [ -d /etc/udev/rules.d ] && [ ! -f /etc/udev/rules.d/99-nida-quectel.rules ]; then
  echo 'ATTRS{idVendor}=="2c7c", ENV{ID_MM_DEVICE_IGNORE}="1"' | $SUDO tee /etc/udev/rules.d/99-nida-quectel.rules >/dev/null 2>&1 \
    && $SUDO udevadm control --reload-rules >/dev/null 2>&1 && $SUDO udevadm trigger >/dev/null 2>&1
  systemctl is-active --quiet ModemManager 2>/dev/null && $SUDO systemctl restart ModemManager >/dev/null 2>&1
fi

find_modem() {  # prints the sysfs USB path of the first Quectel voice modem
  for d in /sys/bus/usb/devices/*; do
    [ -f "$d/idVendor" ] || continue
    [ "$(cat "$d/idVendor")" = "2c7c" ] && { echo "$d"; return 0; }
  done
  return 1
}
MODEM="$(find_modem || true)"
if [ -z "$MODEM" ]; then
  fail "Modem on USB" "plug the EC25 into a USB port (use a powered hub on small PCs), wait 10 s, run this again"
  exit 1
fi
PID="$(cat "$MODEM/idProduct")"
pass "Modem on USB (Quectel 2c7c:$PID at $(basename "$MODEM"))"
if ! ls "$MODEM":*/ttyUSB* >/dev/null 2>&1 && ! ls "$MODEM":*/tty/ttyUSB* >/dev/null 2>&1; then
  # Older kernels don't know the EC25 id: teach the "option" serial driver about it.
  echo "2c7c $PID" | $SUDO tee /sys/bus/usb-serial/drivers/option1/new_id >/dev/null 2>&1 || true
  sleep 3
fi
if ls /dev/ttyUSB* >/dev/null 2>&1; then
  pass "Serial driver ($(ls /dev/ttyUSB* | tr '\n' ' '))"
else
  fail "Serial driver" "no /dev/ttyUSB ports: unplug the modem, plug it back in, run this again"
  exit 1
fi

# ---------------------------------------------------------------- 3. AT setup
step "3/6  Modem setup (SIM, VoLTE, voice over USB)"
$DOCKER compose --profile simbox stop simbox >/dev/null 2>&1 || true  # free the AT port
if command -v python3 >/dev/null 2>&1; then
  $SUDO python3 services/simbox/modem.py setup --reboot || true
  pass "AT setup ran (the SIM Box repeats it at every start)"
else
  warn "AT setup" "python3 not found here; the SIM Box container runs it at start"
fi

# ---------------------------------------------------------------- 4. pair
step "4/6  Pair with Nida"
[ -f .env ] || bash scripts/gen-env.sh >/dev/null || { fail ".env" "scripts/gen-env.sh failed"; exit 1; }
RESP="$(curl -fsS -X POST "$API/simbox/pair" -H 'Content-Type: application/json' \
  -d "{\"code\":\"$CODE\",\"hostname\":\"$(hostname | cut -c1-60)\",\"os\":\"linux\"}" 2>&1)" || {
  fail "Pairing" "Nida did not accept the code (it works once, for 30 minutes). Make a new one on Phones -> Connect SIM Box"
  exit 1
}
json() { python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])" 2>/dev/null || sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"; }
TOKEN="$(echo "$RESP" | json token)"
BOX="$(echo "$RESP" | json box)"
[ -n "$TOKEN" ] && [ -n "$BOX" ] || { fail "Pairing" "unexpected answer from Nida"; exit 1; }

setenv() {  # setenv KEY VALUE: replace or add one line in .env
  if grep -q "^$1=" .env; then
    python3 - "$1" "$2" <<'PY' 2>/dev/null || sed -i "s|^$1=.*|$1=$2|" .env
import sys, re
k, v = sys.argv[1], sys.argv[2]
s = open(".env").read()
s = re.sub(rf"(?m)^{re.escape(k)}=.*$", lambda m: f"{k}={v}", s)
open(".env", "w").write(s)
PY
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}
setenv SIMBOX_TOKEN "$TOKEN"
setenv SIMBOX_BOX_NAME "$BOX"
setenv CALL_TRANSPORT asterisk
setenv SIMBOX_AUTODETECT 1
case "$API" in
  http://localhost:*|http://127.0.0.1:*) setenv SIMBOX_API_URL "" ;;
  *) setenv SIMBOX_API_URL "$API" ;;
esac
grep -q '^SIMBOX_ARI_PASSWORD=change-me' .env && setenv SIMBOX_ARI_PASSWORD "$(head -c 24 /dev/urandom | base64 | tr -d '\n=+/')"
pass "Paired as box \"$BOX\""

# ---------------------------------------------------------------- 5. start
step "5/6  Start the SIM Box (first build takes 5–10 minutes)"
if $DOCKER compose --profile simbox up -d --build simbox voice-worker; then
  pass "SIM Box running"
else
  fail "SIM Box" "the build failed; send the last lines above to support"; exit 1
fi

# ---------------------------------------------------------------- 6. live checklist
step "6/6  Waiting for the first report"
STATUS=""
for _ in $(seq 1 36); do
  STATUS="$(curl -fsS "$API/simbox/status" -H "X-Box-Token: $TOKEN" 2>/dev/null || true)"
  echo "$STATUS" | grep -q '"last_report_at":"' && break
  sleep 5
done
if [ -z "$STATUS" ] || ! echo "$STATUS" | grep -q '"last_report_at":"'; then
  fail "First report" "the box did not report within 3 minutes: docker compose logs simbox"
  exit 1
fi
LINES="$(echo "$STATUS" | python3 -c '
import json, sys
fix = {
  "box": "the SIM Box is not reporting: docker compose logs simbox",
  "modem": "plug the modem in (or use another USB port)",
  "at": "the modem does not answer: unplug it, plug it back in, run this again",
  "sim": "insert the SIM (contacts down) and remove its PIN in a phone first",
  "network": "no operator yet: wait a minute; check the SIM works in a phone",
  "signal": "weak signal: attach both antennas, move the box near a window",
  "volte": "VoLTE not registered: press Restart modem in Nida, or ask STC to enable VoLTE on the SIM",
  "audio": "voice port not ready: press Re-run setup in Nida",
  "line": "add the line in Nida (Phones)",
  "test_call": "make a test call from Nida: Phones -> Test call",
}
for c in json.load(sys.stdin)["checklist"]:
    mark = {"ok": "PASS", "fail": "FAIL", "wait": "WAIT", "todo": "NEXT"}[c["state"]]
    name = c["id"] + (" (" + c["device"] + ")" if c["device"] else "")
    print(mark + "|" + name + "|" + ("" if c["state"] == "ok" else fix.get(c["id"], "")))
' 2>/dev/null)"
while IFS='|' read -r mark name hint; do
  [ -z "$mark" ] && continue
  case "$mark" in
    PASS) pass "$name" ;;
    FAIL) fail "$name" "$hint" ;;
    *) warn "$name" "$hint" ;;
  esac
done <<< "$LINES"
echo "$STATUS" | grep -q '"ready":true' && exit 0 || exit 1
