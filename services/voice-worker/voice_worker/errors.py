"""Provider errors, classified exactly like the API's key_manager so rotation rules match."""


class ProviderError(Exception):
    """kind: rate_limit | server | timeout | network | auth (retryable) | bad_request | unsupported."""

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
    def __init__(self, capability: str, attempts: list[dict]):
        super().__init__(f"all providers failed for {capability}")
        self.capability = capability
        self.attempts = attempts
