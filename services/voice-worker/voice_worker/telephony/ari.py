"""Minimal Asterisk REST Interface (ARI) client: originate, read and hang up channels.

We only need four calls, so this is a few lines of httpx instead of a library.
"""

import json
import logging

import httpx

log = logging.getLogger("nida.ari")


class AriError(Exception):
    pass


class AriClient:
    def __init__(self, base_url: str, user: str, password: str, timeout: float = 5.0, transport=None):
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), auth=(user, password), timeout=timeout, transport=transport
        )

    async def _req(self, method: str, path: str, ok404: bool = False, **kw):
        try:
            r = await self.client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise AriError(f"SIM Box unreachable: {type(exc).__name__}") from exc
        if r.status_code == 404 and ok404:
            return None
        if r.status_code >= 400:
            raise AriError(f"ARI {method} {path} -> {r.status_code}: {r.text[:200]}")
        try:
            return r.json() if r.content else {}
        except ValueError as exc:
            raise AriError(f"ARI {method} {path}: answer was not JSON") from exc

    async def info(self) -> dict:
        return await self._req("GET", "/asterisk/info")

    async def originate(
        self,
        *,
        channel_id: str,
        endpoint: str,
        context: str,
        extension: str = "s",
        timeout: int = 45,
        variables: dict | None = None,
    ) -> dict:
        params = {
            "endpoint": endpoint,
            "context": context,
            "extension": extension,
            "priority": 1,
            "timeout": timeout,
            "channelId": channel_id,
        }
        body = {"variables": variables or {}}
        return await self._req(
            "POST",
            "/channels",
            params=params,
            content=json.dumps(body),
            headers={"Content-Type": "application/json"},
        )

    async def channel(self, channel_id: str) -> dict | None:
        return await self._req("GET", f"/channels/{channel_id}", ok404=True)

    async def hangup(self, channel_id: str, reason: str = "normal") -> None:
        await self._req("DELETE", f"/channels/{channel_id}", ok404=True, params={"reason": reason})

    async def close(self) -> None:
        await self.client.aclose()
