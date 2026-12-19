# Nida jobs worker (arq on Redis): keeps time, calls the API's /internal/* endpoints. Multi-arch (amd64 + arm64).
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
COPY requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install -r /tmp/requirements.txt

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH
RUN groupadd --system --gid 10001 nida \
 && useradd --system --uid 10001 --gid nida --home-dir /app --shell /usr/sbin/nologin nida
COPY --from=build /venv /venv
WORKDIR /app
COPY . .
USER nida
EXPOSE 8200
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=8 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=4)"]
CMD ["arq", "jobs.worker.WorkerSettings"]
