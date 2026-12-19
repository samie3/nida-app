"""Payment provider interface.

Every adapter turns an invoice into a hosted checkout page and turns a provider webhook into a
`WebhookEvent`, *after* verifying it really came from the provider. Unknown or unsigned webhooks
raise `InvalidSignature` and are rejected with HTTP 400 before anything is read from the body.
"""

from dataclasses import dataclass, field

import httpx


class InvalidSignature(Exception):
    """The webhook was not signed by the provider (or was changed on the way)."""


class ProviderError(Exception):
    """The provider refused a request or could not be reached."""


class ProviderNotConfigured(ProviderError):
    pass


@dataclass
class CheckoutRequest:
    invoice_id: str
    invoice_number: str
    amount: int  # halalas, VAT included
    currency: str
    description: str
    customer_email: str
    customer_name: str
    success_url: str
    cancel_url: str
    webhook_url: str


@dataclass
class CheckoutResult:
    url: str
    provider_ref: str  # the provider's id for this checkout (invoice / charge / session)


@dataclass
class WebhookEvent:
    event_id: str  # unique per provider (used for idempotency)
    type: str
    outcome: str  # paid | failed | ignored
    invoice_id: str | None = None  # our invoice id, from metadata
    provider_ref: str | None = None  # provider object id (to match invoices without metadata)
    amount: int | None = None  # halalas
    currency: str | None = None
    reason: str | None = None
    raw: dict = field(default_factory=dict)


class PaymentProvider:
    name = "base"

    def __init__(self, client: httpx.Client | None = None):
        self._client = client

    def client(self) -> httpx.Client:
        return self._client or httpx.Client(timeout=20)

    def configured(self) -> bool:
        return True

    def create_checkout(self, req: CheckoutRequest) -> CheckoutResult:  # pragma: no cover - interface
        raise NotImplementedError

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent:  # pragma: no cover
        raise NotImplementedError


def lower_headers(headers) -> dict[str, str]:
    return {k.lower(): v for k, v in dict(headers).items()}


def to_halalas(amount) -> int:
    """Major units (e.g. 1.5 SAR as number or string) -> integer halalas, without float drift."""
    from decimal import ROUND_HALF_UP, Decimal

    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
