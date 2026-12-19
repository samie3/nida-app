"""KeyManager: pick a healthy key, rotate on failure, fall back to the next provider.

Flow for `run(capability, call)`:
  1. Providers in the org's fallback order for that capability (enabled only).
  2. For each provider, its enabled keys by priority, skipping keys that are cooling down.
  3. Call `call(provider, api_key, config)`. Success -> record usage, return.
     Retryable failure (429 / 5xx / timeout / bad key) -> cool the key down, try the next key,
     then the next provider. A bad request (4xx) stops immediately: another key won't fix it.
  4. Nothing left -> AllProvidersFailed (the caller plays a polite message + schedules a callback).

Cooldown grows with consecutive failures (60s, 120s, 240s ... capped), and a 429 `Retry-After`
is respected. Every attempt is written to `usage_costs` for the cost meter.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crypto import decrypt
from app.key_manager.errors import AllProvidersFailed, ProviderError
from app.models import ApiKey, ProviderSetting, UsageCost

MAX_COOLDOWN = 15 * 60
AUTH_COOLDOWN = 6 * 3600  # a rejected key is probably revoked; check again in a few hours


@dataclass
class CallResult:
    """What a provider call returns to the manager."""

    value: object = None
    units: float = 0
    unit_type: str = "requests"
    cost_usd: float = 0
    provider: str = ""
    key_id: object = None
    attempts: list[dict] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(UTC)


def key_health(key: ApiKey, now: datetime | None = None) -> str:
    """green = ready, yellow = cooling down / recently failing, red = off or rejected."""
    now = now or _now()
    if not key.enabled:
        return "red"
    if key.cooldown_until and key.cooldown_until > now:
        return "red" if (key.last_error or "").startswith("auth") else "yellow"
    if key.consecutive_failures > 0:
        return "yellow"
    return "green"


def provider_health(keys: list[ApiKey], now: datetime | None = None) -> str:
    """green: every key ready. yellow: some key off/cooling but one still usable. red: none usable."""
    if not keys:
        return "unknown"
    states = [key_health(k, now) for k in keys]
    if all(s == "green" for s in states):
        return "green"
    if any(s in ("green", "yellow") for s in states):
        return "yellow"
    return "red"


class KeyManager:
    def __init__(
        self,
        db: Session,
        *,
        cooldown_seconds: int = 60,
        timeout_seconds: float = 20.0,
        clock: Callable[[], datetime] = _now,
    ):
        self.db = db  # tenant-scoped session: only this org's keys are visible
        self.cooldown_seconds = cooldown_seconds
        self.timeout_seconds = timeout_seconds
        self.clock = clock

    # ---------- selection ----------
    def provider_order(self, capability: str) -> list[str]:
        rows = self.db.execute(
            select(ProviderSetting)
            .where(ProviderSetting.capability == capability, ProviderSetting.enabled.is_(True))
            .order_by(ProviderSetting.position)
        ).scalars()
        return [r.provider for r in rows]

    def candidate_keys(self, provider: str) -> list[ApiKey]:
        now = self.clock()
        keys = self.db.execute(
            select(ApiKey)
            .where(ApiKey.provider == provider, ApiKey.enabled.is_(True))
            .order_by(ApiKey.priority, ApiKey.created_at)
        ).scalars()
        return [k for k in keys if not k.cooldown_until or k.cooldown_until <= now]

    # ---------- bookkeeping ----------
    def _success(self, key: ApiKey, capability: str, operation: str, result: CallResult, ms: int) -> None:
        key.consecutive_failures = 0
        key.success_count += 1
        key.cooldown_until = None
        key.last_error = None
        key.last_used_at = self.clock()
        self.db.add(
            UsageCost(
                provider=key.provider,
                api_key_id=key.id,
                capability=capability,
                operation=operation,
                units=Decimal(str(result.units)),
                unit_type=result.unit_type,
                cost_usd=Decimal(str(result.cost_usd)),
                success=True,
                latency_ms=ms,
            )
        )

    def _failure(self, key: ApiKey, capability: str, operation: str, err: ProviderError, ms: int) -> None:
        key.consecutive_failures += 1
        key.failure_count += 1
        key.last_error = f"{err.kind}: {err}"[:500]
        key.last_used_at = self.clock()
        if err.retryable:
            if err.kind == "auth":
                seconds = AUTH_COOLDOWN
            elif err.retry_after:
                seconds = min(float(err.retry_after), MAX_COOLDOWN)
            else:
                seconds = min(self.cooldown_seconds * 2 ** (key.consecutive_failures - 1), MAX_COOLDOWN)
            key.cooldown_until = self.clock() + timedelta(seconds=seconds)
        self.db.add(
            UsageCost(
                provider=key.provider,
                api_key_id=key.id,
                capability=capability,
                operation=operation,
                success=False,
                latency_ms=ms,
                error=key.last_error,
            )
        )

    # ---------- the main loop ----------
    def _plan(self, capability: str, providers: list[str] | None):
        """Providers in order (the org's fallback order, or an explicit list), then their usable keys.

        An explicit `providers` list is used for calls that must stay with one provider, e.g. a voice
        preview (a voice id only exists at its own provider) or a TTS fallback chain built from the
        voices an agent has for each provider.
        """
        order = providers if providers is not None else self.provider_order(capability)
        for provider in order:
            for key in self.candidate_keys(provider):
                yield provider, key

    # ---------- leasing (used by the voice worker through /internal) ----------
    def lease(
        self, capability: str, exclude: set | None = None, providers: list[str] | None = None
    ) -> ApiKey | None:
        """Next usable key for a capability, skipping keys already tried in this attempt chain."""
        skip = {str(x) for x in (exclude or ())}
        for _provider, key in self._plan(capability, providers):
            if str(key.id) not in skip:
                return key
        return None

    def report_success(
        self, key: ApiKey, capability: str, operation: str, result: CallResult, latency_ms: int
    ) -> None:
        self._success(key, capability, operation, result, latency_ms)
        self.db.commit()

    def report_failure(
        self, key: ApiKey, capability: str, operation: str, err: ProviderError, latency_ms: int
    ) -> None:
        self._failure(key, capability, operation, err, latency_ms)
        self.db.commit()

    def run(
        self,
        capability: str,
        call: Callable[[str, str, dict], CallResult],
        operation: str = "",
        providers: list[str] | None = None,
    ) -> CallResult:
        attempts: list[dict] = []
        for provider, key in self._plan(capability, providers):
            start = time.monotonic()
            try:
                result = call(provider, decrypt(key.encrypted_key), key.config or {})
            except ProviderError as err:
                self._failure(key, capability, operation, err, int((time.monotonic() - start) * 1000))
                attempts.append({"provider": provider, "key_id": str(key.id), "error": err.kind})
                self.db.commit()
                if not err.retryable:
                    raise
                continue
            self._success(key, capability, operation, result, int((time.monotonic() - start) * 1000))
            self.db.commit()
            result.provider, result.key_id, result.attempts = provider, key.id, attempts
            return result
        raise AllProvidersFailed(capability, attempts)

    async def arun(
        self,
        capability: str,
        call: Callable[[str, str, dict], Awaitable[CallResult]],
        operation: str = "",
        providers: list[str] | None = None,
    ) -> CallResult:
        """Async twin of `run` for the voice worker / jobs."""
        attempts: list[dict] = []
        for provider, key in self._plan(capability, providers):
            start = time.monotonic()
            try:
                result = await asyncio.wait_for(
                    call(provider, decrypt(key.encrypted_key), key.config or {}), timeout=self.timeout_seconds
                )
            except (ProviderError, TimeoutError) as exc:
                err = exc if isinstance(exc, ProviderError) else ProviderError("timeout", "timed out")
                self._failure(key, capability, operation, err, int((time.monotonic() - start) * 1000))
                attempts.append({"provider": provider, "key_id": str(key.id), "error": err.kind})
                self.db.commit()
                if not err.retryable:
                    raise
                continue
            self._success(key, capability, operation, result, int((time.monotonic() - start) * 1000))
            self.db.commit()
            result.provider, result.key_id, result.attempts = provider, key.id, attempts
            return result
        raise AllProvidersFailed(capability, attempts)
