"""Shared HTTP helpers for provider adapters."""

from collections.abc import AsyncIterator

import httpx

from voice_worker.errors import ProviderError

# Tests can swap in an httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None


def client(timeout: float = 30.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5.0), transport=TRANSPORT)


async def check(resp: httpx.Response) -> None:
    if resp.status_code >= 400:
        await resp.aread()
        retry = resp.headers.get("retry-after")
        raise ProviderError.from_status(
            resp.status_code,
            f"HTTP {resp.status_code}",
            retry_after=float(retry) if retry and retry.isdigit() else None,
        )


def wrap(exc: Exception) -> ProviderError:
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError("timeout", "timed out")
    return ProviderError("network", type(exc).__name__)


async def prime(gen: AsyncIterator) -> AsyncIterator:
    """Fetch the first item now (inside the key-managed call, so failures rotate keys),
    then hand back an iterator that yields it followed by the rest."""
    try:
        first = await gen.__anext__()
    except StopAsyncIteration:

        async def empty():
            return
            yield  # pragma: no cover

        return empty()
    except Exception as exc:  # noqa: BLE001
        raise wrap(exc) from exc

    async def rest():
        yield first
        async for item in gen:
            yield item

    return rest()


def bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}
