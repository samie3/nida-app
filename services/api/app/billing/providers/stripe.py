"""Stripe (international cards). No SDK: two small HTTP calls.

Checkout: POST https://api.stripe.com/v1/checkout/sessions (form-encoded) -> `url`.
Webhook: `Stripe-Signature: t=<unix>,v1=<hex>` where v1 = HMAC-SHA256(whsec, f"{t}.{raw_body}").
Timestamps older than 5 minutes are rejected (replay protection).
"""

import hashlib
import hmac
import json
import time

from app.config import get_settings

from .base import (
    CheckoutRequest,
    CheckoutResult,
    InvalidSignature,
    PaymentProvider,
    ProviderError,
    ProviderNotConfigured,
    WebhookEvent,
    lower_headers,
)

API = "https://api.stripe.com/v1"
TOLERANCE_SECONDS = 300


def signature_header(body: bytes, secret: str, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def verify(body: bytes, header: str, secret: str, now: float | None = None) -> None:
    if not secret or not header:
        raise InvalidSignature("missing stripe signature")
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, []).append(v)
    try:
        ts = int(parts["t"][0])
    except (KeyError, ValueError) as exc:
        raise InvalidSignature("bad stripe timestamp") from exc
    if abs((now or time.time()) - ts) > TOLERANCE_SECONDS:
        raise InvalidSignature("stripe timestamp outside tolerance")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, v) for v in parts.get("v1", [])):
        raise InvalidSignature("bad stripe signature")


class StripeProvider(PaymentProvider):
    name = "stripe"

    def configured(self) -> bool:
        s = get_settings()
        return bool(s.stripe_secret_key and s.stripe_webhook_secret)

    def create_checkout(self, req: CheckoutRequest) -> CheckoutResult:
        key = get_settings().stripe_secret_key
        if not key:
            raise ProviderNotConfigured("STRIPE_SECRET_KEY missing")
        form = {
            "mode": "payment",
            "success_url": req.success_url,
            "cancel_url": req.cancel_url,
            "customer_email": req.customer_email,
            "client_reference_id": req.invoice_id,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": req.currency.lower(),
            "line_items[0][price_data][unit_amount]": str(req.amount),
            "line_items[0][price_data][product_data][name]": req.description,
            "metadata[nida_invoice_id]": req.invoice_id,
            "payment_intent_data[metadata][nida_invoice_id]": req.invoice_id,
        }
        try:
            r = self.client().post(f"{API}/checkout/sessions", data=form, auth=(key, ""))
        except Exception as exc:  # noqa: BLE001
            raise ProviderError("stripe_unreachable") from exc
        if r.status_code >= 300:
            raise ProviderError(f"stripe_{r.status_code}")
        data = r.json()
        return CheckoutResult(url=data["url"], provider_ref=data["id"])

    def parse_webhook(self, headers, body: bytes) -> WebhookEvent:
        verify(body, lower_headers(headers).get("stripe-signature", ""), get_settings().stripe_webhook_secret)
        event = json.loads(body)
        kind = str(event.get("type", ""))
        obj = (event.get("data") or {}).get("object") or {}
        meta = obj.get("metadata") or {}
        outcome = "ignored"
        if kind in {"checkout.session.completed", "checkout.session.async_payment_succeeded"}:
            outcome = "paid" if obj.get("payment_status") == "paid" else "ignored"
        elif kind in {"checkout.session.async_payment_failed", "checkout.session.expired"}:
            outcome = "failed"
        return WebhookEvent(
            event_id=str(event.get("id")),
            type=kind,
            outcome=outcome,
            invoice_id=meta.get("nida_invoice_id") or obj.get("client_reference_id"),
            provider_ref=obj.get("id"),
            amount=obj.get("amount_total"),
            currency=(obj.get("currency") or "").upper() or None,
            raw={"id": event.get("id"), "type": kind, "object_id": obj.get("id")},
        )
