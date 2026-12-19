"""Fake provider for development and tests. Same rules as the real ones: webhooks must carry a valid
HMAC-SHA256 signature (`X-Fake-Signature: <hex>` over the raw body with FAKE_WEBHOOK_SECRET)."""

import hashlib
import hmac
import json
import uuid

from app.config import get_settings

from .base import (
    CheckoutRequest,
    CheckoutResult,
    InvalidSignature,
    PaymentProvider,
    WebhookEvent,
    lower_headers,
)


def sign(body: bytes, secret: str | None = None) -> str:
    key = (secret or get_settings().fake_webhook_secret).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


class FakeProvider(PaymentProvider):
    name = "fake"

    def create_checkout(self, req: CheckoutRequest) -> CheckoutResult:
        ref = "fake_" + uuid.uuid4().hex[:16]
        # A page inside our own web app that lets a developer "pay" (see /billing/fake-pay).
        return CheckoutResult(
            url=f"{req.success_url}{'&' if '?' in req.success_url else '?'}fake={ref}", provider_ref=ref
        )

    def parse_webhook(self, headers, body: bytes) -> WebhookEvent:
        h = lower_headers(headers)
        given = h.get("x-fake-signature", "")
        if not given or not hmac.compare_digest(given, sign(body)):
            raise InvalidSignature("bad fake signature")
        data = json.loads(body)
        status = data.get("status")
        return WebhookEvent(
            event_id=str(data["id"]),
            type=str(data.get("type", "payment")),
            outcome="paid" if status == "paid" else "failed" if status == "failed" else "ignored",
            invoice_id=data.get("invoice_id"),
            provider_ref=data.get("ref"),
            amount=data.get("amount"),
            currency=data.get("currency"),
            reason=data.get("reason"),
            raw=data,
        )
