"""13.13: single-use "Talk to it" tickets are shared through Redis across voice-worker copies."""

import os

import pytest

from voice_worker.tickets import RedisUsedTickets, UsedTickets, make_used_tickets


def _redis_url() -> str:
    url = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/0")
    try:
        import redis

        redis.Redis.from_url(url, socket_connect_timeout=1).ping()
    except Exception:  # noqa: BLE001
        pytest.skip("Redis is not running")
    return url


def test_memory_store_allows_each_ticket_once():
    t = UsedTickets()
    assert t.claim("ticket-1234567890")
    assert not t.claim("ticket-1234567890")
    assert t.claim("ticket-other-123456")


def test_two_worker_copies_share_used_tickets_in_redis():
    url = _redis_url()
    a, b = RedisUsedTickets(url, ttl=60), RedisUsedTickets(url, ttl=60)
    ticket = "tkt-" + os.urandom(8).hex()
    assert a.claim(ticket)
    assert not b.claim(ticket)  # the other copy refuses it
    assert not a.claim(ticket)
    # The ticket itself is never stored, only its hash.
    assert not a.r.keys(f"*{ticket}*")


def test_redis_down_falls_back_to_memory():
    store = RedisUsedTickets("redis://127.0.0.1:1/0", ttl=60)
    assert store.claim("tkt-fallback-123456")
    assert not store.claim("tkt-fallback-123456")


def test_factory_picks_memory_without_redis_url(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert make_used_tickets().backend == "memory"
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("TICKET_STORE", "memory")
    assert make_used_tickets().backend == "memory"
    monkeypatch.setenv("TICKET_STORE", "auto")
    assert make_used_tickets().backend == "redis"
