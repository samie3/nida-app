#!/usr/bin/env bash
# Create .env from .env.example with fresh random secrets (Linux / macOS / WSL / VPS).
#
#   bash scripts/gen-env.sh                      # this PC (http://localhost:3000)
#   bash scripts/gen-env.sh --domain nida.example.com   # a server with HTTPS (docker-compose.prod.yml)
#   bash scripts/gen-env.sh --force              # replace an existing .env (makes a .env.bak copy first)
#   bash scripts/gen-env.sh --online https://nida-xxxx.onrender.com   # link the online standby copy
#
# Secrets filled: SECRET_KEY, ENCRYPTION_KEY (Fernet), INTERNAL_API_TOKEN, SYNC_TOKEN, SIMBOX_ARI_PASSWORD,
# POSTGRES_PASSWORD (+ DATABASE_URL), FAKE_WEBHOOK_SECRET, MOYASAR_WEBHOOK_SECRET.
# Keys you get from a provider (Stripe whsec_..., API keys) are left empty: paste them yourself.
# Windows PowerShell twin: scripts/gen-env.ps1
set -euo pipefail

cd "$(dirname "$0")/.."
domain=""
online=""
force=0
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) domain="${2:?--domain needs a value, e.g. nida.example.com}"; shift 2 ;;
    --domain=*) domain="${1#*=}"; shift ;;
    --online) online="${2:?--online needs the online copy address}"; shift 2 ;;
    --online=*) online="${1#*=}"; shift ;;
    --force) force=1; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
domain="${domain#https://}"; domain="${domain#http://}"; domain="${domain%%/*}"

if [ -f .env ] && [ "$force" -ne 1 ]; then
  echo ".env already exists. Nothing changed. (Use --force to replace it; your old one is kept as .env.bak.)" >&2
  echo "WARNING: replacing ENCRYPTION_KEY or POSTGRES_PASSWORD on a running install breaks saved keys / the database." >&2
  exit 1
fi
[ -f .env ] && cp .env .env.bak

rand() {  # url-safe random text, $1 bytes of randomness
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 "$1" | tr -d '\n=' | tr '+/' '-_'
  else
    head -c "$1" /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_'
  fi
}
fernet() {  # a real Fernet key: 32 random bytes, url-safe base64 WITH padding (44 chars)
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr -d '\n' | tr '+/' '-_'
  else
    head -c 32 /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_'
  fi
}

pg_pass="$(rand 24)"
declare -A val=(
  [SECRET_KEY]="$(rand 48)"
  [ENCRYPTION_KEY]="$(fernet)"
  [INTERNAL_API_TOKEN]="$(rand 32)"
  [SYNC_TOKEN]="$(rand 32)"
  [SYNC_ROLE]="primary"
  [SIMBOX_ARI_PASSWORD]="$(rand 24)"
  [POSTGRES_PASSWORD]="$pg_pass"
  [DATABASE_URL]="postgresql://nida:${pg_pass}@db:5432/nida"
  [FAKE_WEBHOOK_SECRET]="$(rand 32)"
  [MOYASAR_WEBHOOK_SECRET]="$(rand 32)"
)
online="${online%/}"
if [ -n "$online" ]; then  # this PC is the main copy: sync with the online copy and keep it awake
  val[SYNC_PEER_URL]="$online"
  val[ONLINE_URL]="$online"
fi
if [ -n "$domain" ]; then
  val[DOMAIN]="$domain"
  val[APP_ENV]="production"
  val[APP_URL]="https://$domain"
  val[CORS_ORIGINS]="https://$domain"
  val[NEXT_PUBLIC_SITE_URL]="https://$domain"
  val[VOICE_WORKER_PUBLIC_URL]="wss://$domain"
  val[COOKIE_SECURE]="true"
fi

tmp="$(mktemp)"
seen=""
while IFS= read -r line || [ -n "$line" ]; do
  key="${line%%=*}"
  if [[ "$line" =~ ^[A-Z_][A-Z0-9_]*= ]] && [ -n "${val[$key]+x}" ]; then
    rest="${line#*=}"
    comment=""
    # keep an inline "   # explanation" comment
    if [[ "$rest" =~ ([[:space:]]+#.*)$ ]]; then comment="${BASH_REMATCH[1]}"; fi
    printf '%s=%s%s\n' "$key" "${val[$key]}" "$comment" >>"$tmp"
    seen="$seen $key "
  else
    printf '%s\n' "$line" >>"$tmp"
  fi
done <.env.example
# Variables not present in .env.example (DOMAIN) are appended.
for key in "${!val[@]}"; do
  case "$seen" in *" $key "*) ;; *) printf '%s=%s\n' "$key" "${val[$key]}" >>"$tmp" ;; esac
done
mv "$tmp" .env
chmod 600 .env

echo "Created .env with new random secrets."
[ -n "$domain" ] && echo "Set up for https://$domain (production). Start with:" \
  && echo "  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build"
[ -z "$domain" ] && echo "Start with:  docker compose up -d --build   then open http://localhost:3000"
echo "IMPORTANT: keep a private copy of .env (password manager). Without ENCRYPTION_KEY saved provider keys cannot be read."
