"""Errors raised by provider calls, classified so the manager knows what to do next."""


class ProviderError(Exception):
    """A provider call failed.

    kind:
      * "rate_limit" (429)      -> cool this key down, try the next key
      * "server" (5xx)          -> cool down, try next key
      * "timeout" / "network"   -> cool down, try next key
      * "auth" (401/403)        -> the key is bad: long cooldown, try next key
      * "bad_request" (4xx)     -> our request is wrong: another key won't help, stop
    """

    RETRYABLE = {"rate_limit", "server", "timeout", "network", "auth"}

    def __init__(
        self, kind: str, message: str = "", status: int | None = None, retry_after: float | None = None
    ):
        super().__init__(message or kind)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in self.RETRYABLE

    @classmethod
    def from_status(cls, status: int, message: str = "", retry_after: float | None = None) -> "ProviderError":
        if status == 429:
            kind = "rate_limit"
        elif status in (401, 403):
            kind = "auth"
        elif status >= 500:
            kind = "server"
        else:
            kind = "bad_request"
        return cls(kind, message or f"HTTP {status}", status=status, retry_after=retry_after)


class AllProvidersFailed(Exception):
    """Every key of every provider in the fallback order failed (or none is configured)."""

    def __init__(self, capability: str, attempts: list[dict]):
        super().__init__(f"all providers failed for {capability}")
        self.capability = capability
        self.attempts = attempts
