"""The "Talk to it" tickets are single-use. Which tickets were already used is shared through Redis, so
several voice-worker copies can run behind a load balancer and a ticket still opens one session only.

Without Redis (local dev, tests) the list is kept in memory, which is correct for one process.
If Redis stops answering mid-run we fall back to memory and log a warning (tickets expire after
~2 minutes, so the window for a reuse across copies is tiny and the API still checks the signature).
"""

import logging
import os
import time

log = logging.getLogger("nida.voice.tickets")
KEY_PREFIX = "nida:voice:ticket:"


class UsedTickets:
    """In-memory store (one process)."""

    backend = "memory"

    def __init__(self, ttl: float = 600.0):
        self.ttl = ttl
        self._seen: dict[str, float] = {}

    def claim(self, ticket: str) -> bool:
        now = time.monotonic()
        self._seen = {t: at for t, at in self._seen.items() if now - at < self.ttl}
        if ticket in self._seen:
            return False
        self._seen[ticket] = now
        return True


class RedisUsedTickets:
    """SET key NX EX ttl: the first copy to claim a ticket wins, everyone else is refused."""

    backend = "redis"

    def __init__(self, url: str, ttl: float = 600.0, client=None):
        import hashlib

        import redis

        self._hash = lambda t: hashlib.sha256(t.encode()).hexdigest()  # never store the ticket itself
        self.ttl = int(ttl)
        self.r = client or redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        self.fallback = UsedTickets(ttl)

    def claim(self, ticket: str) -> bool:
        try:
            return bool(self.r.set(KEY_PREFIX + self._hash(ticket), "1", nx=True, ex=self.ttl))
        except Exception as exc:  # noqa: BLE001 - Redis down: keep working on this copy
            log.warning("ticket store: Redis error (%s), using memory", type(exc).__name__)
            return self.fallback.claim(ticket)


def make_used_tickets(ttl: float = 600.0):
    """TICKET_STORE=auto (default: Redis when REDIS_URL is set) | redis | memory."""
    mode = os.getenv("TICKET_STORE", "auto").lower()
    url = os.getenv("REDIS_URL", "")
    if mode == "memory" or not url:
        return UsedTickets(ttl)
    try:
        return RedisUsedTickets(url, ttl)
    except Exception as exc:  # noqa: BLE001 - redis package missing or bad URL
        log.warning("ticket store: Redis unavailable (%s), using memory", type(exc).__name__)
        return UsedTickets(ttl)
