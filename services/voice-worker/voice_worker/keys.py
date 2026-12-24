"""Key-managed provider calls for the voice worker.

The worker never stores keys. For every provider call it leases the next usable key from the API's
key_manager (`/internal/keys/lease`) and reports the outcome (`/internal/keys/report`). So rotation,
cooldowns, health lights and the usage meter stay in one place, exactly as for API calls:

    result = await keys.arun("tts", call, providers=["cartesia", "azure"])

`call(provider, api_key, config)` returns a `CallResult` or raises `ProviderError`.
Retryable errors (429/5xx/timeout/bad key) -> next key, then next provider. A bad request stops.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from voice_worker.errors import AllProvidersFailed, ProviderError


@dataclass
class Lease:
    provider: str
    key_id: str
    api_key: str
    config: dict = field(default_factory=dict)


@dataclass
class CallResult:
    value: object = None
    units: float = 0
    unit_type: str = "requests"
    cost_usd: float = 0
    provider: str = ""
    attempts: list[dict] = field(default_factory=list)


class KeySource(Protocol):
    async def lease(
        self, capability: str, exclude: list[str], providers: list[str] | None
    ) -> Lease | None: ...

    async def report(
        self,
        lease: Lease,
        capability: str,
        operation: str,
        ok: bool,
        error: ProviderError | None,
        result: CallResult | None,
        latency_ms: int,
    ) -> None: ...


class ApiKeySource:
    """Leases keys from the API's key_manager over the internal network."""

    def __init__(
        self,
        org_id: str,
        base_url: str,
        token: str,
        client: httpx.AsyncClient | None = None,
        call_id: str | None = None,
    ):
        self.org_id = org_id
        self.call_id = call_id  # Phase 4 cost meter: phone calls tag every spend with their call id
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Internal-Token": token}
        self.client = client or httpx.AsyncClient(timeout=5.0, trust_env=False)

    async def lease(self, capability: str, exclude: list[str], providers: list[str] | None) -> Lease | None:
        # The key service itself failing (API down, 5xx, odd answer) is a ProviderError, so the call's
        # normal "provider failed" handling speaks to the customer instead of the call crashing.
        try:
            r = await self.client.post(
                f"{self.base_url}/internal/keys/lease",
                json={
                    "org_id": self.org_id,
                    "capability": capability,
                    "exclude": exclude,
                    "providers": providers,
                },
                headers=self.headers,
            )
        except httpx.HTTPError as exc:
            raise ProviderError("network", f"key service unreachable: {type(exc).__name__}") from exc
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise ProviderError("server", f"key service said {r.status_code}", status=r.status_code)
        try:
            d = r.json()
            return Lease(d["provider"], d["key_id"], d["api_key"], d.get("config") or {})
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ProviderError("server", "key service answer unreadable") from exc

    async def report(self, lease, capability, operation, ok, error, result, latency_ms) -> None:
        body = {
            "org_id": self.org_id,
            "key_id": lease.key_id,
            "capability": capability,
            "operation": operation,
            "ok": ok,
            "latency_ms": latency_ms,
        }
        if error is not None:
            body.update(error_kind=error.kind, message=str(error)[:300], retry_after=error.retry_after)
        if result is not None:
            body.update(units=result.units, unit_type=result.unit_type, cost_usd=result.cost_usd)
        if self.call_id:
            body["call_id"] = self.call_id
        try:
            await self.client.post(f"{self.base_url}/internal/keys/report", json=body, headers=self.headers)
        except httpx.HTTPError:
            pass  # usage reporting must never break a live call

    async def aclose(self) -> None:
        await self.client.aclose()


class KeyedCaller:
    def __init__(self, source: KeySource, timeout: float = 20.0):
        self.source = source
        self.timeout = timeout

    async def arun(
        self,
        capability: str,
        call: Callable[[str, str, dict], Awaitable[CallResult]],
        operation: str = "",
        providers: list[str] | None = None,
        timeout: float | None = None,
    ) -> CallResult:
        tried: list[str] = []
        attempts: list[dict] = []
        while True:
            lease = await self.source.lease(capability, tried, providers)
            if lease is None:
                raise AllProvidersFailed(capability, attempts)
            tried.append(lease.key_id)
            start = time.monotonic()
            try:
                result = await asyncio.wait_for(
                    call(lease.provider, lease.api_key, lease.config), timeout=timeout or self.timeout
                )
            except (ProviderError, TimeoutError) as exc:
                err = exc if isinstance(exc, ProviderError) else ProviderError("timeout", "timed out")
                ms = int((time.monotonic() - start) * 1000)
                await self.source.report(lease, capability, operation, False, err, None, ms)
                attempts.append({"provider": lease.provider, "key_id": lease.key_id, "error": err.kind})
                if not err.retryable:
                    raise err from None
                continue
            ms = int((time.monotonic() - start) * 1000)
            await self.source.report(lease, capability, operation, True, None, result, ms)
            result.provider, result.attempts = lease.provider, attempts
            return result


class MemoryKeySource:
    """In-memory key source for tests and local demos: {capability: [(provider, key_id, api_key), ...]}.

    Mimics the API: tried keys are skipped, failed retryable keys cool down for this session.
    """

    def __init__(
        self, keys: dict[str, list[tuple[str, str, str]]], order: dict[str, list[str]] | None = None
    ):
        self.keys = keys
        self.order = order or {}
        self.cooling: set[str] = set()
        self.reports: list[dict] = []

    async def lease(self, capability, exclude, providers):
        candidates = self.keys.get(capability, [])
        order = providers if providers is not None else self.order.get(capability)
        if order is not None:
            candidates = [c for p in order for c in candidates if c[0] == p]
        for provider, key_id, api_key in candidates:
            if key_id not in exclude and key_id not in self.cooling:
                return Lease(provider, key_id, api_key, {})
        return None

    async def report(self, lease, capability, operation, ok, error, result, latency_ms):
        self.reports.append(
            {"provider": lease.provider, "key_id": lease.key_id, "capability": capability, "ok": ok}
        )
        if error is not None and error.retryable:
            self.cooling.add(lease.key_id)
