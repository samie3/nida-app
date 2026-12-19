"""How the API asks the voice-worker to place or end calls.

The dialer only knows this small interface; tests swap in a fake. The real one
POSTs to the voice-worker's /telephony/* endpoints with the shared internal token.
"""

import logging
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger("nida.dispatch")


class DispatchError(Exception):
    pass


class Dispatcher(Protocol):
    def originate(self, payload: dict) -> None: ...

    def hangup(self, call_id: str, reason: str = "stopped") -> None: ...

    def stop_all(self, org_id: str) -> None: ...


class HttpDispatcher:
    def __init__(self, base_url: str, token: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _post(self, path: str, body: dict) -> None:
        try:
            r = httpx.post(
                f"{self.base_url}{path}",
                json=body,
                headers={"X-Internal-Token": self.token},
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise DispatchError(f"voice-worker unreachable: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise DispatchError(f"voice-worker said {r.status_code}: {r.text[:200]}")

    def originate(self, payload: dict) -> None:
        self._post("/telephony/outbound", payload)

    def hangup(self, call_id: str, reason: str = "stopped") -> None:
        self._post("/telephony/hangup", {"call_id": call_id, "reason": reason})

    def stop_all(self, org_id: str) -> None:
        self._post("/telephony/stop-all", {"org_id": org_id})


_override: Dispatcher | None = None


def get_dispatcher() -> Dispatcher:
    if _override is not None:
        return _override
    s = get_settings()
    return HttpDispatcher(s.voice_worker_url, s.internal_api_token)


def set_dispatcher(d: Dispatcher | None) -> None:
    """Tests (and a future in-process transport) replace the dispatcher here."""
    global _override
    _override = d


def safe(fn, *args) -> bool:
    """Best effort (used by Stop All): never let a voice-worker hiccup block the database change."""
    try:
        fn(*args)
        return True
    except DispatchError as exc:
        log.warning("dispatch failed: %s", exc)
        return False
