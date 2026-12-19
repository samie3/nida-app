"""Tiny HTTP health endpoint for the jobs worker (GET /health on JOBS_HEALTH_PORT, default 8200).

The worker has no web server of its own; this lets Docker, the CI smoke test and uptime monitors see
that the worker process is alive and can reach Redis. No extra dependencies: plain asyncio.
"""

import asyncio
import json
import logging
import os

log = logging.getLogger("nida.jobs.health")


async def _status(redis) -> dict:
    ok = True
    try:
        if redis is not None:
            await asyncio.wait_for(redis.ping(), timeout=2)
    except Exception:  # noqa: BLE001 - report, don't crash
        ok = False
    return {"status": "ok" if ok else "degraded", "service": "jobs", "redis": "ok" if ok else "down"}


async def start_health_server(
    redis, port: int | None = None, host: str = "0.0.0.0"
) -> asyncio.AbstractServer:  # noqa: S104
    port = int(port if port is not None else os.environ.get("JOBS_HEALTH_PORT", "8200"))

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            while (await asyncio.wait_for(reader.readline(), timeout=5)) not in (b"\r\n", b"\n", b""):
                pass
            path = line.split(b" ")[1] if len(line.split(b" ")) > 1 else b"/"
            if path.split(b"?")[0] == b"/health":
                body = await _status(redis)
                code = "200 OK" if body["status"] == "ok" else "503 Service Unavailable"
            else:
                body, code = {"detail": "not_found"}, "404 Not Found"
            data = json.dumps(body).encode()
            writer.write(
                f"HTTP/1.1 {code}\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
                "Connection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (TimeoutError, ConnectionError, IndexError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, host, port)
    log.info("jobs health endpoint on :%s/health", port)
    return server
