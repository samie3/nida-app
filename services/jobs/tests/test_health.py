"""The jobs worker answers GET /health (used by Docker, the CI smoke test and monitors)."""

import asyncio
import json


async def _get(port: int, path: str) -> tuple[str, dict]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    await writer.drain()
    raw = await reader.read()
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    return head.split(b"\r\n")[0].decode(), json.loads(body)


class FakeRedis:
    def __init__(self, ok=True):
        self.ok = ok

    async def ping(self):
        if not self.ok:
            raise ConnectionError("down")
        return True


def test_health_ok_and_degraded():
    from jobs.health import start_health_server

    async def run():
        server = await start_health_server(FakeRedis(), port=0, host="127.0.0.1")
        port = server.sockets[0].getsockname()[1]
        status, body = await _get(port, "/health")
        assert status.endswith("200 OK") and body == {"status": "ok", "service": "jobs", "redis": "ok"}
        status, _ = await _get(port, "/nope")
        assert "404" in status
        server.close()
        bad = await start_health_server(FakeRedis(ok=False), port=0, host="127.0.0.1")
        status, body = await _get(bad.sockets[0].getsockname()[1], "/health")
        assert "503" in status and body["redis"] == "down"
        bad.close()

    asyncio.run(run())
