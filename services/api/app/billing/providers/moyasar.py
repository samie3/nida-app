"""Moyasar (Saudi; mada, Apple Pay, STC Pay, cards).

Checkout: POST https://api.moyasar.com/v1/invoices (basic auth with the secret key) -> hosted `url`.
Webhook: Moyasar puts the shared `secret_token` you set in the dashboard inside the JSON body.
We compare it in constant time, then match the payment to our invoice by metadata or invoice id.
"""

import hmac
import json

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

API = "https://api.moyasar.com/v1"
PAID = {"payment_paid", "invoice_paid"}
FAILED = {"payment_failed", "payment_expired", "payment_canceled", "invoice_expired", "invoice_canceled"}


class MoyasarProvider(PaymentProvider):
    name = "moyasar"

    def configured(self) -> bool:
        s = get_settings()
        return bool(s.moyasar_secret_key and s.moyasar_webhook_secret)

    def create_checkout(self, req: CheckoutRequest) -> CheckoutResult:
        s = get_settings()
        if not s.moyasar_secret_key:
            raise ProviderNotConfigured("MOYASAR_SECRET_KEY missing")
        payload = {
            "amount": req.amount,
            "currency": req.currency,
            "description": req.description,
            "callback_url": req.webhook_url,
            "success_url": req.success_url,
            "back_url": req.cancel_url,
            "metadata": {"nida_invoice_id": req.invoice_id, "nida_invoice_number": req.invoice_number},
        }
        try:
            r = self.client().post(f"{API}/invoices", json=payload, auth=(s.moyasar_secret_key, ""))
        except Exception as exc:  # noqa: BLE001
            raise ProviderError("moyasar_unreachable") from exc
        if r.status_code >= 300:
            raise ProviderError(f"moyasar_{r.status_code}")
        data = r.json()
        return CheckoutResult(url=data["url"], provider_ref=data["id"])

    def parse_webhook(self, headers, body: bytes) -> WebhookEvent:
        secret = get_settings().moyasar_webhook_secret
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise InvalidSignature("not json") from exc
        token = str(data.get("secret_token") or "") if isinstance(data, dict) else ""
        if not secret or not token or not hmac.compare_digest(token, secret):
            raise InvalidSignature("bad moyasar secret_token")
        kind = str(data.get("type", ""))
        obj = data.get("data") or {}
        meta = obj.get("metadata") or {}
        return WebhookEvent(
            event_id=str(data.get("id") or f"{obj.get('id')}:{kind}"),
            type=kind,
            outcome="paid" if kind in PAID else "failed" if kind in FAILED else "ignored",
            invoice_id=meta.get("nida_invoice_id"),
            provider_ref=obj.get("invoice_id") or obj.get("id"),
            amount=obj.get("amount"),
            currency=obj.get("currency"),
            reason=(obj.get("source") or {}).get("message"),
            raw={k: v for k, v in data.items() if k != "secret_token"},
        )
