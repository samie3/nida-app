"""Sliding-window rate limiter (login, sign-up, demo form, resend e-mail).

Shared across every API process through Redis (`RATE_LIMIT_BACKEND=redis`, the default outside tests),
so a second API copy can't be used to dodge the login limit. If Redis is down the limiter falls back
to in-process memory for a short while instead of locking everyone out or letting everyone in
unchecked, and logs a warning. Tests and plain local runs can use `RATE_LIMIT_BACKEND=memory`.

Same interface for both stores: is_blocked(key), hit(key), reset(key), clear().
"""

import logging
import threading
import time
import uuid
from collections import defaultdict, deque

from app.config import get_settings

log = logging.getLogger("nida.ratelimit")
RETRY_REDIS_AFTER = 30.0  # seconds to stay on memory after a Redis error before trying again


class MemoryStore:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float, window: int) -> deque[float]:
        q = self._hits[key]
        while q and now - q[0] > window:
            q.popleft()
        return q

    def count(self, key: str, window: int) -> int:
        with self._lock:
            return len(self._prune(key, time.monotonic(), window))

    def add(self, key: str, window: int) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now, window).append(now)

    def delete(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self, prefix: str) -> None:
        with self._lock:
            for k in [k for k in self._hits if k.startswith(prefix)]:
                self._hits.pop(k, None)


class RedisStore:
    """One sorted set per key: members = unique hit ids, scores = hit time (wall clock)."""

    def __init__(self, url: str) -> None:
        import redis

        self.r = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    def count(self, key: str, window: int) -> int:
        now = time.time()
        pipe = self.r.pipeline()
        pipe.zremrangebyscore(key, 0, now - window)
        pipe.zcard(key)
        return int(pipe.execute()[1])

    def add(self, key: str, window: int) -> None:
        now = time.time()
        pipe = self.r.pipeline()
        pipe.zadd(key, {f"{now:.6f}:{uuid.uuid4().hex[:8]}": now})
        pipe.zremrangebyscore(key, 0, now - window)
        pipe.expire(key, int(window) + 5)
        pipe.execute()

    def delete(self, key: str) -> None:
        self.r.delete(key)

    def clear(self, prefix: str) -> None:
        keys = list(self.r.scan_iter(match=f"{prefix}*", count=500))
        if keys:
            self.r.delete(*keys)


def _make_shared_store():
    s = get_settings()
    backend = (s.rate_limit_backend or "auto").lower()
    if backend == "memory" or (backend == "auto" and s.app_env == "test"):
        return None
    try:
        return RedisStore(s.redis_url)
    except Exception as exc:  # redis package missing or bad URL
        log.warning("rate limit: Redis unavailable (%s), using memory", type(exc).__name__)
        return None


class RateLimiter:
    """`name` keeps keys of different limiters apart in Redis (nida:rl:<name>:<key>)."""

    def __init__(self, max_attempts: int, window_seconds: int, name: str = "default", store=None):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self.prefix = f"nida:rl:{name}:"
        self._memory = MemoryStore()
        self._shared = store
        self._shared_ready = store is not None
        self._down_until = 0.0

    # The Redis store is created lazily so importing a router never opens a connection.
    def _store(self):
        if not self._shared_ready:
            self._shared = _make_shared_store()
            self._shared_ready = True
        if self._shared is not None and time.monotonic() >= self._down_until:
            return self._shared
        return self._memory

    @property
    def backend(self) -> str:
        return "redis" if isinstance(self._store(), RedisStore) else "memory"

    def _run(self, op: str, key: str):
        store = self._store()
        try:
            return getattr(store, op)(self.prefix + key, self.window)
        except Exception as exc:
            if store is self._memory:
                raise
            log.warning("rate limit: Redis error (%s), memory for %ss", type(exc).__name__, RETRY_REDIS_AFTER)
            self._down_until = time.monotonic() + RETRY_REDIS_AFTER
            return getattr(self._memory, op)(self.prefix + key, self.window)

    def is_blocked(self, key: str) -> bool:
        return self._run("count", key) >= self.max_attempts

    def hit(self, key: str) -> None:
        self._run("add", key)

    def reset(self, key: str) -> None:
        self._memory.delete(self.prefix + key)
        store = self._store()
        if store is not self._memory:
            try:
                store.delete(self.prefix + key)
            except Exception:  # noqa: BLE001 - best effort; the window expires anyway
                log.warning("rate limit: could not reset %s in Redis", self.prefix)

    def clear(self) -> None:
        self._memory.clear(self.prefix)
        store = self._store()
        if store is not self._memory:
            try:
                store.clear(self.prefix)
            except Exception:  # noqa: BLE001
                log.warning("rate limit: could not clear %s in Redis", self.prefix)
