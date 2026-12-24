"""Phase 4 helpers for phone calls (used by whoever runs the `agent` call handler).

    agent = await smart_agent(api_url, token, call_id)       # compiled agent, every smart upgrade applied
    keys = KeyedCaller(ApiKeySource(org_id, api_url, token, call_id=call_id))   # cost meter per call
    engine = ConversationEngine(agent, keys, io, ...)
    ...
    await report_metrics(api_url, token, call_id, engine.metrics())           # latency meter (1.15)

`smart_agent` returns None when the API has no agent for the call (the caller then falls back to its
own resolution). Reporting never raises: a meter must not break a live call.
Shadow mode (10.3): `shadow_draft()` asks the API for the line the AI would say while a human talks.
"""

import logging

import httpx

log = logging.getLogger("nida.smart")


def _client(base_url: str, token: str, transport=None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        headers={"X-Internal-Token": token},
        timeout=10.0,
        transport=transport,
        trust_env=False,
    )


async def smart_agent(base_url: str, token: str, call_id: str, transport=None) -> dict | None:
    async with _client(base_url, token, transport) as c:
        try:
            r = await c.get(f"/internal/smart/calls/{call_id}/agent")
        except httpx.HTTPError as exc:
            log.warning("smart agent unavailable for %s: %s", call_id, type(exc).__name__)
            return None
        if r.status_code != 200:
            return None
        try:
            data = r.json()
        except ValueError:
            return None
        return data if isinstance(data, dict) else None


async def report_metrics(base_url: str, token: str, call_id: str, metrics: dict, transport=None) -> bool:
    body = {k: v for k, v in (metrics or {}).items() if v is not None}
    body["latencies_ms"] = [int(x) for x in body.get("latencies_ms", [])][:500]
    async with _client(base_url, token, transport) as c:
        try:
            r = await c.post(f"/internal/smart/calls/{call_id}/metrics", json=body)
        except httpx.HTTPError:
            return False
        return r.status_code == 200


async def shadow_draft(
    base_url: str, token: str, call_id: str, customer_text: str, history: list[dict], transport=None
) -> str | None:
    async with _client(base_url, token, transport) as c:
        try:
            r = await c.post(
                f"/internal/smart/calls/{call_id}/shadow",
                json={"customer_text": customer_text[:2000], "history": history[-30:]},
            )
        except httpx.HTTPError:
            return None
        if r.status_code != 200:
            return None
        try:
            data = r.json()
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        return data.get("suggestion") if data.get("ok") else None


class SmartApi:
    """The three Phase 4 calls bound to one API (what the phone `agent` handler uses; tests pass a fake)."""

    def __init__(self, base_url: str, token: str, transport=None):
        self.base_url, self.token, self.transport = base_url, token, transport

    async def agent(self, call_id: str) -> dict | None:
        return await smart_agent(self.base_url, self.token, call_id, self.transport)

    async def metrics(self, call_id: str, metrics: dict) -> bool:
        return await report_metrics(self.base_url, self.token, call_id, metrics, self.transport)

    async def shadow(self, call_id: str, customer_text: str, history: list[dict]) -> str | None:
        return await shadow_draft(self.base_url, self.token, call_id, customer_text, history, self.transport)


def default_smart_api() -> SmartApi:
    from voice_worker.config import get_settings

    s = get_settings()
    return SmartApi(s.api_internal_url, s.internal_api_token)
