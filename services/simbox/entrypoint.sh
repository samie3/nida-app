#!/bin/sh
# Fill the config templates from environment variables, find + configure the modems (AT setup,
# VoLTE, voice over USB), then run Asterisk + the health reporter (with self-heal) + the SMS gateway.
# If one stops, the container exits and Docker restarts it (restart: unless-stopped).
set -eu

: "${SIMBOX_ARI_USER:=nida}"
: "${SIMBOX_ARI_PASSWORD:?set SIMBOX_ARI_PASSWORD in .env}"
: "${INTERNAL_API_TOKEN:?set INTERNAL_API_TOKEN in .env}"
: "${SIMBOX_BOX_NAME:=main}"
: "${NIDA_VOICE_HOST:=voice-worker:9092}"        # AudioSocket (host:port) of the voice-worker
: "${NIDA_VOICE_HTTP:=http://voice-worker:8100}" # voice-worker HTTP (inbound decisions)
: "${NIDA_API_HTTP:=http://api:8000}"            # API HTTP (incoming SMS, Phase 3)
: "${QUECTEL_DATA_PORT:=/dev/ttyUSB2}"           # used only when no modem is found yet (hot-plug)
: "${QUECTEL_AUDIO_PORT:=/dev/ttyUSB1}"
: "${SIMBOX_AUTODETECT:=1}"                      # 0 = keep the two ports above, skip the AT setup
: "${SIMBOX_SETUP_FILE:=/var/lib/nida/setup.json}"
export SIMBOX_SETUP_FILE

fill() {
  sed -e "s|@@ARI_USER@@|${SIMBOX_ARI_USER}|g" \
      -e "s|@@ARI_PASSWORD@@|${SIMBOX_ARI_PASSWORD}|g" \
      -e "s|@@TOKEN@@|${INTERNAL_API_TOKEN}|g" \
      -e "s|@@BOX@@|${SIMBOX_BOX_NAME}|g" \
      -e "s|@@VOICE_HOST@@|${NIDA_VOICE_HOST}|g" \
      -e "s|@@VOICE_HTTP@@|${NIDA_VOICE_HTTP}|g" \
      -e "s|@@API_HTTP@@|${NIDA_API_HTTP}|g" \
      -e "s|@@DATA_PORT@@|${QUECTEL_DATA_PORT}|g" \
      -e "s|@@AUDIO_PORT@@|${QUECTEL_AUDIO_PORT}|g" \
      "$1" > "$2"
}

for f in quectel.conf extensions.conf ari.conf http.conf; do
  fill "/opt/nida/templates/$f" "/etc/asterisk/$f"
done

mkdir -p "$(dirname "$SIMBOX_SETUP_FILE")"
if [ "$SIMBOX_AUTODETECT" = "1" ]; then
  # Finds every EC25 by USB id, fixes its settings (SIM check, VoLTE/IMS, MBN auto-select, voice over
  # USB) and writes one [quectelN] section per modem. A modem whose VoLTE settings changed is
  # restarted once. Never blocks the start: with no modem, Asterisk keeps retrying the default ports.
  python3 /opt/nida/modem.py setup --reboot --write-conf /etc/asterisk/quectel.conf \
    --template /opt/nida/templates/quectel.conf --json-out "$SIMBOX_SETUP_FILE" || true
fi

chown -R asterisk:asterisk /etc/asterisk /var/lib/asterisk /var/log/asterisk /var/spool/asterisk /var/run/asterisk 2>/dev/null || true
chmod 640 /etc/asterisk/ari.conf /etc/asterisk/extensions.conf

asterisk -f -U asterisk -G asterisk &
AST=$!
python3 /opt/nida/health_reporter.py &
REP=$!
python3 /opt/nida/sms_gateway.py &
SMS=$!

trap 'kill $AST $REP $SMS 2>/dev/null' TERM INT
# Exit as soon as one stops (POSIX sh has no "wait -n": poll).
while kill -0 $AST 2>/dev/null && kill -0 $REP 2>/dev/null && kill -0 $SMS 2>/dev/null; do sleep 2; done
kill $AST $REP $SMS 2>/dev/null || true
exit 1
