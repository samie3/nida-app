"""Tap Payments (GCC; mada, Apple Pay, cards).

Checkout: POST https://api.tap.company/v2/charges with source `src_all` -> `transaction.url`.
Webhook: header `hashstring` = HMAC-SHA256(secret key) of
  x_id{id}x_amount{amount}x_currency{currency}x_gateway_reference{ref.gateway}
  x_payment_reference{ref.payment}x_status{status}x_created{transaction.created}
with the amount formatted to the currency's decimals (SAR: 2). See developers.tap.company/docs/webhook.
"""

import hashlib
import hmac
import json
from decimal import Decimal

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
    to_halalas,
)

API = "https://api.tap.company/v2"
THREE_DECIMALS = {"BHD", "KWD", "OMR", "JOD"}
FAILED = {"FAILED", "DECLINED", "CANCELLED", "ABANDONED", "TIMEDOUT", "VOID", "RESTRICTED", "UNKNOWN"}


def _fmt(amount, currency: str) -> str:
    places = 3 if currency.upper() in THREE_DECIMALS else 2
    return f"{Decimal(str(amount)):.{places}f}"


def hash_string(charge: dict, secret: str) -> str:
    ref = charge.get("reference") or {}
    tx = charge.get("transaction") or {}
    msg = (
        f"x_id{charge.get('id', '')}"
        f"x_amount{_fmt(charge.get('amount', 0), str(charge.get('currency', 'SAR')))}"
        f"x_currency{charge.get('currency', '')}"
        f"x_gateway_reference{ref.get('gateway', '') or ''}"
        f"x_payment_reference{ref.get('payment', '') or ''}"
        f"x_status{charge.get('status', '')}"
        f"x_created{tx.get('created', '')}"
    )
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


class TapProvider(PaymentProvider):
    name = "tap"

    def configured(self) -> bool:
        return bool(get_settings().tap_secret_key)

    def create_checkout(self, req: CheckoutRequest) -> CheckoutResult:
        key = get_settings().tap_secret_key
        if not key:
            raise ProviderNotConfigured("TAP_SECRET_KEY missing")
        first, _, last = (req.customer_name or "Customer").partition(" ")
        payload = {
            "amount": float(Decimal(req.amount) / 100),
            "currency": req.currency,
            "description": req.description,
            "customer": {"first_name": first, "last_name": last or "-", "email": req.customer_email},
            "source": {"id": "src_all"},
            "redirect": {"url": req.success_url},
            "post": {"url": req.webhook_url},
            "reference": {"order": req.invoice_number, "transaction": req.invoice_id},
            "metadata": {"nida_invoice_id": req.invoice_id},
        }
        try:
            r = self.client().post(f"{API}/charges", json=payload, headers={"Authorization": f"Bearer {key}"})
        except Exception as exc:  # noqa: BLE001
            raise ProviderError("tap_unreachable") from exc
        if r.status_code >= 300:
            raise ProviderError(f"tap_{r.status_code}")
        data = r.json()
        return CheckoutResult(url=data["transaction"]["url"], provider_ref=data["id"])

    def parse_webhook(self, headers, body: bytes) -> WebhookEvent:
        key = get_settings().tap_secret_key
        given = lower_headers(headers).get("hashstring", "")
        try:
            charge = json.loads(body)
        except ValueError as exc:
            raise InvalidSignature("not json") from exc
        if not key or not given or not isinstance(charge, dict):
            raise InvalidSignature("missing tap hashstring")
        if not hmac.compare_digest(given, hash_string(charge, key)):
            raise InvalidSignature("bad tap hashstring")
        status = str(charge.get("status", "")).upper()
        meta = charge.get("metadata") or {}
        return WebhookEvent(
            event_id=f"{charge.get('id')}:{status}",
            type=f"charge.{status.lower()}",
            outcome="paid" if status == "CAPTURED" else "failed" if status in FAILED else "ignored",
            invoice_id=meta.get("nida_invoice_id") or (charge.get("reference") or {}).get("transaction"),
            provider_ref=charge.get("id"),
            amount=to_halalas(charge.get("amount", 0)),
            currency=charge.get("currency"),
            reason=(charge.get("response") or {}).get("message"),
            raw=charge,
        )
