"""Payment provider registry. Pick one with BILLING_PROVIDER=fake|moyasar|tap|stripe."""

from app.config import get_settings

from .base import (
    CheckoutRequest,
    CheckoutResult,
    InvalidSignature,
    PaymentProvider,
    ProviderError,
    ProviderNotConfigured,
    WebhookEvent,
)
from .fake import FakeProvider
from .moyasar import MoyasarProvider
from .stripe import StripeProvider
from .tap import TapProvider

PROVIDERS: dict[str, type[PaymentProvider]] = {
    "fake": FakeProvider,
    "moyasar": MoyasarProvider,
    "tap": TapProvider,
    "stripe": StripeProvider,
}

# Tests can swap in an adapter that uses a mocked HTTP client.
_overrides: dict[str, PaymentProvider] = {}


def get_provider(name: str | None = None) -> PaymentProvider:
    settings = get_settings()
    name = name or settings.billing_provider
    if name == "fake" and settings.is_production:
        # The fake adapter lets anyone "pay" without money. It must never run in production.
        raise ProviderNotConfigured("the fake payment provider is refused in production")
    if name in _overrides:
        return _overrides[name]
    if name not in PROVIDERS:
        raise ProviderNotConfigured(f"unknown provider {name}")
    return PROVIDERS[name]()


def override_provider(name: str, provider: PaymentProvider | None) -> None:
    if provider is None:
        _overrides.pop(name, None)
    else:
        _overrides[name] = provider


__all__ = [
    "PROVIDERS",
    "CheckoutRequest",
    "CheckoutResult",
    "InvalidSignature",
    "PaymentProvider",
    "ProviderError",
    "ProviderNotConfigured",
    "WebhookEvent",
    "get_provider",
    "override_provider",
]
