# Nida voice worker (Pipecat): "Talk to it" WebSocket + AudioSocket for SIM Box calls. Multi-arch (amd64 + arm64).
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
COPY requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install -r /tmp/requirements.txt

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH
# libgomp1: needed by onnxruntime (Silero voice-activity detection).
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 nida \
 && useradd --system --uid 10001 --gid nida --home-dir /app --shell /usr/sbin/nologin nida
COPY --from=build /venv /venv
WORKDIR /app
COPY . .
USER nida
EXPOSE 8100 9092
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=12 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=4)"]
# One process: sessions live in memory (single-use tickets, active sessions).
# No access log: the talk URL carries a short-lived ticket that should not end up in logs.
CMD ["uvicorn", "voice_worker.main:app", "--host", "0.0.0.0", "--port", "8100", "--ws-max-size", "1048576", "--no-access-log"]
