#!/bin/sh
# Starts API (127.0.0.1:8000), jobs worker and the web app ($PORT, public) in one Render container.
# If any of the three stops, the container exits and Render restarts it.
set -eu

export APP_ENV="${APP_ENV:-production}"
URL="${APP_URL:-${RENDER_EXTERNAL_URL:-http://localhost:${PORT:-10000}}}"
export APP_URL="$URL" CORS_ORIGINS="${CORS_ORIGINS:-$URL}" COOKIE_SECURE="${COOKIE_SECURE:-true}"
export API_INTERNAL_URL="http://127.0.0.1:8000"
# Render serves through Cloudflare, which keeps whatever X-Forwarded-For a visitor sends; the web proxy
# reads the visitor IP from Cloudflare's own header instead (login rate limits, audit log).
export CLIENT_IP_HEADER="${CLIENT_IP_HEADER:-cf-connecting-ip}"
# Free plan has no voice worker in the cloud (it runs on your PC with the modem).
export VOICE_WORKER_URL="${VOICE_WORKER_URL:-http://127.0.0.1:8100}"
# The online copy is the standby: it never dials (no modem here) and runs the other timed jobs only
# while the PC copy is not syncing (SYNC_TOKEN set on both, docs/DEPLOY.md "Online + home").
export SYNC_ROLE="${SYNC_ROLE:-standby}"
# A stable Fernet key derived from SECRET_KEY when ENCRYPTION_KEY is not set.
if [ -z "${ENCRYPTION_KEY:-}" ]; then
  ENCRYPTION_KEY="$(/venv-api/bin/python /app/derive_key.py)"
  export ENCRYPTION_KEY
fi

# WhatsApp linked by QR: OFF by default here. It needs ~80-120 MB more memory (the free plan has 512 MB),
# and Render's free disk is wiped on every restart/deploy and the service sleeps when idle, so the phone
# would have to be linked again often. Set WA_BRIDGE=on to try it anyway.
BRIDGE_PID=""
if [ "${WA_BRIDGE:-off}" = "on" ] && [ -f /app/wa-bridge/src/index.js ]; then
  export WA_BRIDGE_URL="http://127.0.0.1:8090"
fi

cd /app/api
tries=0
until /venv-api/bin/alembic upgrade head; do
  tries=$((tries + 1)); [ "$tries" -ge 30 ] && { echo "migrations failed" >&2; exit 1; }
  echo "database not ready (try $tries), retrying" >&2; sleep 3
done
/venv-api/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips '*' &
API_PID=$!

i=0
until /venv-api/bin/python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2)" 2>/dev/null; do
  i=$((i+1)); [ "$i" -ge 60 ] && { echo "api did not start" >&2; exit 1; }; sleep 1
done

(cd /app/jobs && JOBS_HEALTH_PORT=0 exec /venv-jobs/bin/arq jobs.worker.WorkerSettings) &
JOBS_PID=$!

if [ -n "${WA_BRIDGE_URL:-}" ] && [ "${WA_BRIDGE:-off}" = "on" ]; then
  (cd /app/wa-bridge && PORT=8090 HOST=127.0.0.1 API_URL=http://127.0.0.1:8000 DATA_DIR=/data/wa \
    exec node --max-old-space-size=96 src/index.js) &
  BRIDGE_PID=$!
fi

cd /app/web
PORT="${PORT:-10000}" HOSTNAME=0.0.0.0 node --max-old-space-size=192 server.js &
WEB_PID=$!

# dash has no "wait -n": poll until any child exits, then exit so Render restarts the service.
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$JOBS_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null \
  && { [ -z "$BRIDGE_PID" ] || kill -0 "$BRIDGE_PID" 2>/dev/null; }; do sleep 5; done
echo "a process stopped; exiting so Render restarts the service" >&2
exit 1
