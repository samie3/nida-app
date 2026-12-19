"""13.13: the login limit is shared through Redis, with an in-memory fallback when Redis is down."""

import os
import uuid

import pytest

from app.ratelimit import MemoryStore, RateLimiter, RedisStore


def _redis_store() -> RedisStore:
    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    try:
        store = RedisStore(url)
        store.r.ping()
    except Exception:  # noqa: BLE001
        pytest.skip("Redis is not running")
    return store


def test_memory_limiter_blocks_after_max_attempts_and_resets():
    lim = RateLimiter(3, 60, name="t-mem", store=None)
    lim._shared_ready = True  # memory only
    for _ in range(3):
        assert not lim.is_blocked("a@b.c")
        lim.hit("a@b.c")
    assert lim.is_blocked("a@b.c")
    assert not lim.is_blocked("other@b.c")
    lim.reset("a@b.c")
    assert not lim.is_blocked("a@b.c")
    assert lim.backend == "memory"


def test_two_api_copies_share_the_login_limit_through_redis():
    store = _redis_store()
    name = f"t-{uuid.uuid4().hex[:6]}"
    copy_a = RateLimiter(3, 60, name=name, store=store)
    copy_b = RateLimiter(3, 60, name=name, store=_redis_store())  # a second API process
    assert copy_a.backend == "redis"
    copy_a.hit("x@y.z")
    copy_b.hit("x@y.z")
    assert not copy_a.is_blocked("x@y.z")
    copy_b.hit("x@y.z")
    assert copy_a.is_blocked("x@y.z")  # blocked on BOTH copies
    assert copy_b.is_blocked("x@y.z")
    copy_a.reset("x@y.z")
    assert not copy_b.is_blocked("x@y.z")
    copy_a.hit("k1")
    copy_a.clear()
    assert store.count(copy_a.prefix + "k1", 60) == 0


def test_redis_down_falls_back_to_memory_and_keeps_limiting():
    dead = RedisStore("redis://127.0.0.1:1/0")  # nothing listens on port 1
    lim = RateLimiter(2, 60, name="t-dead", store=dead)
    lim.hit("ip")
    lim.hit("ip")
    assert lim.is_blocked("ip")  # still limited (memory), not wide open
    assert lim.backend == "memory"


def test_memory_store_window_prunes_old_hits(monkeypatch):
    import app.ratelimit as rl

    t = [1000.0]
    monkeypatch.setattr(rl.time, "monotonic", lambda: t[0])
    s = MemoryStore()
    s.add("k", 10)
    t[0] += 11
    assert s.count("k", 10) == 0
