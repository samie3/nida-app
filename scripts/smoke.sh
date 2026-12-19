#!/usr/bin/env bash
# Smoke test for a running stack (docker compose up -d). Checks every service's health endpoint.
# Then: the public pages render, and a new company can sign up and log in through the web app's /api proxy.
# Usage: bash scripts/smoke.sh        (exit code 0 = everything answers)
#        WEB=http://127.0.0.1:3000 API=http://127.0.0.1:8000 bash scripts/smoke.sh   (other ports)
set -u
fail=0
check() {  # name url [expected text]
  local name=$1 url=$2 want=${3:-}
  for i in $(seq 1 30); do
    body=$(curl -fsS --max-time 5 "$url" 2>/dev/null) && { [ -z "$want" ] || grep -q "$want" <<<"$body"; } && {
      echo "OK    $name  $url"; return 0; }
    sleep 2
  done
  echo "FAIL  $name  $url  (last answer: ${body:-none})"; fail=1
}
WEB=${WEB:-http://127.0.0.1:3000}
API=${API:-http://127.0.0.1:8000}
VOICE=${VOICE:-http://127.0.0.1:8100}
JOBS=${JOBS:-http://127.0.0.1:8200}
check "api"            "$API/health" '"ok"'
check "api ready"      "$API/health/ready" '"redis":"ok"'
check "voice-worker"   "$VOICE/health" '"voice-worker"'
check "jobs"           "$JOBS/health" '"redis": "ok"'
check "web page"       "$WEB/ar/health"
check "web -> api"     "$WEB/api/health" '"ok"'
check "web manifest"   "$WEB/manifest.webmanifest" 'standalone'
check "service worker" "$WEB/sw.js" 'nida'
check "landing (ar)"   "$WEB/ar" '<html'
check "landing (en)"   "$WEB/en" '<html'
check "login page"     "$WEB/ar/login" '<html'
check "signup page"    "$WEB/ar/signup" '<html'

# Sign up -> session -> log out -> log in again, all through the web app (same path as a browser).
jar=$(mktemp)
email="smoke-$(date +%s)-$RANDOM@example.com"
pass="Smoke-test-$RANDOM-pass!"
post() {  # path json -> prints "HTTP_CODE BODY"
  curl -sS --max-time 20 -b "$jar" -c "$jar" -X POST "$WEB/api$1" -H 'Content-Type: application/json' \
    -H 'Accept: application/json' -H 'X-Requested-With: nida' --data "$2" -w '\n%{http_code}' 2>&1
}
step() {  # name want_code output
  local code=${3##*$'\n'}
  if [ "$code" = "$2" ]; then echo "OK    $1 ($code)"; else echo "FAIL  $1 (got ${code}: ${3%$'\n'*})"; fail=1; fi
}
out=$(post /auth/signup "{\"org_name\":\"Smoke Co\",\"full_name\":\"Smoke Test\",\"email\":\"$email\",\"password\":\"$pass\",\"locale\":\"ar\",\"accept_terms\":true}")
step "signup via /api" 201 "$out"
out=$(curl -sS --max-time 20 -b "$jar" "$WEB/api/auth/me" -w '\n%{http_code}')
step "session after signup" 200 "$out"
out=$(post /auth/logout '{}')
step "logout" 204 "$out"
out=$(curl -sS --max-time 20 -b "$jar" "$WEB/api/auth/me" -w '\n%{http_code}')
step "no session after logout" 401 "$out"
out=$(post /auth/login "{\"email\":\"$email\",\"password\":\"$pass\"}")
step "login via /api" 200 "$out"
out=$(curl -sS --max-time 20 -b "$jar" "$WEB/api/reports/overview" -w '\n%{http_code}')
step "reports with session" 200 "$out"
out=$(curl -sS --max-time 20 -b "$jar" "$WEB/api/google/reports/export" -w '\n%{http_code}')
step "google sheet export status" 200 "$out"
out=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$WEB/ar/reports")
[ "$out" = "307" ] || [ "$out" = "302" ] && echo "OK    private page redirects to login ($out)" || { echo "FAIL  /ar/reports without session ($out)"; fail=1; }
rm -f "$jar"
exit $fail
