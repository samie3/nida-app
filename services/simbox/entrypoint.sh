#!/bin/sh
# Fill the config templates from environment variables, then run Asterisk + the health reporter
# + the SMS gateway (Phase 3).
# If either stops, the container exits and Docker restarts it (restart: unless-stopped).
set -eu

: "${SIMBOX_ARI_USER:=nida}"
: "${SIMBOX_ARI_PASSWORD:?set SIMBOX_ARI_PASSWORD in .env}"
: "${INTERNAL_API_TOKEN:?set INTERNAL_API_TOKEN in .env}"
: "${SIMBOX_BOX_NAME:=main}"
: "${NIDA_VOICE_HOST:=voice-worker:9092}"        # AudioSocket (host:port) of the voice-worker
: "${NIDA_VOICE_HTTP:=http://voice-worker:8100}" # voice-worker HTTP (inbound decisions)
: "${NIDA_API_HTTP:=http://api:8000}"            # API HTTP (incoming SMS, Phase 3)
: "${QUECTEL_DATA_PORT:=/dev/ttyUSB2}"
: "${QUECTEL_AUDIO_PORT:=/dev/ttyUSB1}"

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
chown -R asterisk:asterisk /etc/asterisk /var/lib/asterisk /var/log/asterisk /var/spool/asterisk /var/run/asterisk 2>/dev/null || true
chmod 640 /etc/asterisk/ari.conf /etc/asterisk/extensions.conf

asterisk -f -U asterisk -G asterisk &
AST=$!
python3 /opt/nida/health_reporter.py &
REP=$!
python3 /opt/nida/sms_gateway.py &
SMS=$!

trap 'kill $AST $REP $SMS 2>/dev/null' TERM INT
# Exit as soon as one of the two stops (POSIX sh has no "wait -n": poll).
while kill -0 $AST 2>/dev/null && kill -0 $REP 2>/dev/null && kill -0 $SMS 2>/dev/null; do sleep 2; done
kill $AST $REP $SMS 2>/dev/null || true
exit 1
