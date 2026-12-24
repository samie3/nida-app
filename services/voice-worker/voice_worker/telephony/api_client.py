"""How the voice-worker talks to the API's /internal/* endpoints (shared X-Internal-Token)."""

import logging

import httpx

log = logging.getLogger("nida.telephony")


class ApiError(Exception):
    pass


class NidaApi:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0, transport=None):
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-Internal-Token": token},
            timeout=timeout,
            transport=transport,
        )

    async def _req(self, method: str, path: str, **kw) -> dict:
        try:
            r = await self.client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise ApiError(f"api unreachable: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise ApiError(f"api said {r.status_code} on {path}: {r.text[:200]}")
        try:
            return r.json() if r.content else {}
        except ValueError as exc:
            raise ApiError(f"api answer on {path} was not JSON") from exc

    async def context(self, call_id: str) -> dict:
        """Last compliance check + what the agent needs. allowed=False means: do not dial."""
        return await self._req("GET", f"/internal/calls/{call_id}/context")

    async def event(self, call_id: str, status: str, **fields) -> dict:
        body = {"status": status, **{k: v for k, v in fields.items() if v is not None}}
        return await self._req("POST", f"/internal/calls/{call_id}/events", json=body)

    async def upload_recording(self, call_id: str, wav: bytes) -> dict:
        return await self._req(
            "PUT", f"/internal/calls/{call_id}/recording", content=wav, headers={"Content-Type": "audio/wav"}
        )

    async def inbound(self, box: str, device: str, from_number: str) -> dict:
        return await self._req(
            "POST", "/internal/calls/inbound", json={"box": box, "device": device, "from_number": from_number}
        )

    async def opt_out(self, call_id: str) -> dict:
        return await self._req("POST", f"/internal/calls/{call_id}/opt-out")

    async def close(self) -> None:
        await self.client.aclose()
