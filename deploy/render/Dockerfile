# Nida on Render's FREE plan: web + API + jobs in ONE container (free plan = one small web service,
# no background workers). Database and Redis are Render's free Postgres and Key Value (render.yaml).
# The voice worker + SIM Box are NOT here: they run on your own PC next to the modem (docker-compose.yml).

# --- web build ---
FROM node:26-bookworm-slim AS web
WORKDIR /w
ENV NEXT_TELEMETRY_DISABLED=1
# Public address baked into canonical links, sitemap and social cards. Render passes its env vars to the
# build as build args: NEXT_PUBLIC_SITE_URL if you set one (own domain), else the service's own
# RENDER_EXTERNAL_URL (e.g. https://nida-8yqc.onrender.com). "nida.onrender.com" is not this service.
ARG NEXT_PUBLIC_SITE_URL
ARG RENDER_EXTERNAL_URL
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
RUN rm -rf node_modules/.cache .next \
 && NEXT_PUBLIC_SITE_URL="${NEXT_PUBLIC_SITE_URL:-${RENDER_EXTERNAL_URL:-https://nida-8yqc.onrender.com}}" npm run build

# --- WhatsApp QR bridge deps (only started when WA_BRIDGE=on, see start.sh) ---
FROM node:26-bookworm-slim AS wabridge
WORKDIR /b
COPY services/wa-bridge/package.json services/wa-bridge/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY services/wa-bridge/src ./src

# --- python deps (separate venvs so api and jobs pins never clash) ---
FROM python:3.12-slim AS py
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/api/requirements.txt /tmp/api.txt
COPY services/jobs/requirements.txt /tmp/jobs.txt
RUN python -m venv /venv-api && /venv-api/bin/pip install -r /tmp/api.txt \
 && python -m venv /venv-jobs && /venv-jobs/bin/pip install -r /tmp/jobs.txt

# --- run ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    UPLOAD_DIR=/data/uploads RECORDINGS_DIR=/data/recordings
COPY --from=web /usr/local/bin/node /usr/local/bin/node
RUN groupadd --system --gid 10001 nida \
 && useradd --system --uid 10001 --gid nida --home-dir /app --shell /usr/sbin/nologin nida \
 && mkdir -p /data/uploads /data/recordings /data/wa && chown -R nida:nida /data
COPY --from=py /venv-api /venv-api
COPY --from=py /venv-jobs /venv-jobs
COPY services/api /app/api
COPY services/jobs /app/jobs
COPY --from=web /w/public /app/web/public
COPY --from=web /w/.next/standalone /app/web
COPY --from=web /w/.next/static /app/web/.next/static
COPY --from=wabridge /b /app/wa-bridge
COPY deploy/render/start.sh deploy/render/derive_key.py /app/
RUN chmod +x /app/start.sh
USER nida
EXPOSE 10000
CMD ["/app/start.sh"]
