# Nida API (FastAPI). Multi-arch: python:3.12-slim and every wheel used exist for amd64 + arm64.
# --- build: install dependencies into a virtualenv (keeps pip caches/compilers out of the final image) ---
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
COPY requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install -r /tmp/requirements.txt

# --- run ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH \
    UPLOAD_DIR=/data/uploads RECORDINGS_DIR=/data/recordings
# Fixed non-root user (uid 10001) so volume permissions are the same on every machine.
RUN groupadd --system --gid 10001 nida \
 && useradd --system --uid 10001 --gid nida --home-dir /app --shell /usr/sbin/nologin nida \
 && mkdir -p /data/uploads /data/recordings \
 && chown -R nida:nida /data
COPY --from=build /venv /venv
WORKDIR /app
COPY --chown=root:root . .
RUN chmod +x docker-entrypoint.sh
USER nida
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=12 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# Waits for the database, applies migrations (RUN_MIGRATIONS=true, the default), then starts the API.
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
