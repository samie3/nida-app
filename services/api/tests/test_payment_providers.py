"""Real provider adapters: signature checks (offline) and checkout calls against a mocked HTTP API."""

import hashlib
import hmac
import json
import time

import httpx
import pytest

from app.billing.providers import InvalidSignature
from app.billing.providers.base import CheckoutRequest, to_halalas
from app.billing.providers.moyasar import MoyasarProvider
from app.billing.providers.stripe import StripeProvider, signature_header
from app.billing.providers.tap import TapProvider, hash_string
from app.config import get_settings


@pytest.fixture
def keys(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "moyasar_secret_key", "sk_test_moyasar")
    monkeypatch.setattr(s, "moyasar_webhook_secret", "moyasar-shared-secret")
    monkeypatch.setattr(s, "tap_secret_key", "sk_test_tap")
    monkeypatch.setattr(s, "stripe_secret_key", "sk_test_stripe")
    monkeypatch.setattr(s, "stripe_webhook_secret", "whsec_test")
    return s


REQ = CheckoutRequest(
    invoice_id="11111111-1111-1111-1111-111111111111",
    invoice_number="NIDA-202612-ABC123",
    amount=91885,
    currency="SAR",
    description="Nida AI Growth (month)",
    customer_email="o@x.sa",
    customer_name="Sara Ali",
    success_url="https://app/ok",
    cancel_url="https://app/cancel",
    webhook_url="https://app/api/billing/webhooks/x",
)


def test_to_halalas_no_float_drift():
    assert to_halalas(918.85) == 91885 and to_halalas("0.1") == 10 and to_halalas(1) == 100


def test_stripe_signature(keys):
    body = json.dumps(
        {
            "id": "evt_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_1",
                    "payment_status": "paid",
                    "amount_total": 91885,
                    "currency": "sar",
                    "metadata": {"nida_invoice_id": REQ.invoice_id},
                }
            },
        }
    ).encode()
    p = StripeProvider()
    ev = p.parse_webhook({"Stripe-Signature": signature_header(body, "whsec_test")}, body)
    assert (ev.outcome, ev.invoice_id, ev.amount, ev.currency) == ("paid", REQ.invoice_id, 91885, "SAR")
    with pytest.raises(InvalidSignature):
        p.parse_webhook({"stripe-signature": signature_header(body, "whsec_other")}, body)
    with pytest.raises(InvalidSignature):  # tampered body
        p.parse_webhook({"stripe-signature": signature_header(body, "whsec_test")}, body + b" ")
    with pytest.raises(InvalidSignature):  # replay of an old event
        old = signature_header(body, "whsec_test", ts=int(time.time()) - 3600)
        p.parse_webhook({"stripe-signature": old}, body)
    with pytest.raises(InvalidSignature):
        p.parse_webhook({}, body)


def test_tap_hashstring(keys):
    charge = {
        "id": "chg_1",
        "status": "CAPTURED",
        "amount": 918.85,
        "currency": "SAR",
        "reference": {"gateway": "gw1", "payment": "pay1"},
        "transaction": {"created": "1698392202943"},
        "metadata": {"nida_invoice_id": REQ.invoice_id},
    }
    msg = "x_idchg_1x_amount918.85x_currencySARx_gateway_referencegw1x_payment_referencepay1x_statusCAPTUREDx_created1698392202943"
    expected = hmac.new(b"sk_test_tap", msg.encode(), hashlib.sha256).hexdigest()
    assert hash_string(charge, "sk_test_tap") == expected
    body = json.dumps(charge).encode()
    ev = TapProvider().parse_webhook({"hashstring": expected}, body)
    assert (ev.outcome, ev.amount, ev.invoice_id) == ("paid", 91885, REQ.invoice_id)
    tampered = json.dumps(charge | {"amount": 1.0}).encode()
    with pytest.raises(InvalidSignature):
        TapProvider().parse_webhook({"hashstring": expected}, tampered)
    with pytest.raises(InvalidSignature):
        TapProvider().parse_webhook({}, body)
    failed = charge | {"status": "DECLINED"}
    ev = TapProvider().parse_webhook(
        {"hashstring": hash_string(failed, "sk_test_tap")}, json.dumps(failed).encode()
    )
    assert ev.outcome == "failed"


def test_moyasar_secret_token(keys):
    event = {
        "id": "evt_m1",
        "type": "payment_paid",
        "secret_token": "moyasar-shared-secret",
        "data": {"id": "pay_1", "invoice_id": "inv_m1", "amount": 91885, "currency": "SAR", "metadata": {}},
    }
    ev = MoyasarProvider().parse_webhook({}, json.dumps(event).encode())
    assert (ev.outcome, ev.provider_ref, ev.amount) == ("paid", "inv_m1", 91885)
    assert "secret_token" not in ev.raw  # never stored
    with pytest.raises(InvalidSignature):
        MoyasarProvider().parse_webhook({}, json.dumps(event | {"secret_token": "guess"}).encode())
    with pytest.raises(InvalidSignature):
        MoyasarProvider().parse_webhook({}, b"not json")


def test_unconfigured_providers_reject_everything(monkeypatch):
    s = get_settings()
    for k in ("moyasar_webhook_secret", "tap_secret_key", "stripe_webhook_secret"):
        monkeypatch.setattr(s, k, "")
    body = json.dumps({"secret_token": "", "id": "x"}).encode()
    for p in (MoyasarProvider(), TapProvider(), StripeProvider()):
        with pytest.raises(InvalidSignature):
            p.parse_webhook({"hashstring": "", "stripe-signature": "t=1,v1=x"}, body)


def _mock(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_checkout_calls(keys):
    seen = {}

    def moyasar(req: httpx.Request):
        seen["moyasar"] = (req.url.path, json.loads(req.content), req.headers["authorization"])
        return httpx.Response(201, json={"id": "inv_m1", "url": "https://checkout.moyasar.com/inv_m1"})

    r = MoyasarProvider(_mock(moyasar)).create_checkout(REQ)
    assert r.url.startswith("https://checkout.moyasar.com") and r.provider_ref == "inv_m1"
    path, body, auth = seen["moyasar"]
    assert path == "/v1/invoices" and body["amount"] == 91885 and body["metadata"]["nida_invoice_id"]
    assert auth.startswith("Basic ")

    def tap(req: httpx.Request):
        seen["tap"] = json.loads(req.content)
        return httpx.Response(200, json={"id": "chg_1", "transaction": {"url": "https://tap/pay"}})

    r = TapProvider(_mock(tap)).create_checkout(REQ)
    assert (
        r.url == "https://tap/pay"
        and seen["tap"]["amount"] == 918.85
        and seen["tap"]["source"]["id"] == "src_all"
    )

    def stripe(req: httpx.Request):
        seen["stripe"] = req.content.decode()
        return httpx.Response(200, json={"id": "cs_1", "url": "https://checkout.stripe.com/cs_1"})

    r = StripeProvider(_mock(stripe)).create_checkout(REQ)
    assert r.provider_ref == "cs_1" and "unit_amount%5D=91885" in seen["stripe"]


def test_provider_errors_become_502(keys, monkeypatch):
    from app.billing.providers import ProviderError, override_provider

    def down(req):
        return httpx.Response(500, json={})

    with pytest.raises(ProviderError):
        StripeProvider(_mock(down)).create_checkout(REQ)

    from tests.phase5 import signup_verified

    monkeypatch.setattr(get_settings(), "billing_provider", "stripe")
    override_provider("stripe", StripeProvider(_mock(down)))
    try:
        c = signup_verified("e@x.sa", "E")
        r = c.post("/billing/checkout", json={"plan_code": "starter"})
        assert r.status_code == 502 and r.json()["detail"] == "payment_provider_unavailable"
        assert c.get("/billing/invoices").json() == []  # nothing half-created
    finally:
        override_provider("stripe", None)


def test_stripe_webhook_end_to_end(keys, monkeypatch):
    from app.billing.providers import override_provider
    from tests.phase5 import signup_verified

    def ok(req):
        return httpx.Response(200, json={"id": "cs_e2e", "url": "https://checkout.stripe.com/cs_e2e"})

    monkeypatch.setattr(get_settings(), "billing_provider", "stripe")
    override_provider("stripe", StripeProvider(_mock(ok)))
    try:
        c = signup_verified("s@x.sa", "S")
        inv_id = c.post("/billing/checkout", json={"plan_code": "growth"}).json()["invoice_id"]
        body = json.dumps(
            {
                "id": "evt_e2e",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_e2e",
                        "payment_status": "paid",
                        "amount_total": 91885,
                        "currency": "sar",
                        "metadata": {"nida_invoice_id": inv_id},
                    }
                },
            }
        ).encode()
        bad = c.post("/billing/webhooks/stripe", content=body, headers={"stripe-signature": "t=1,v1=00"})
        assert bad.status_code == 400
        r = c.post(
            "/billing/webhooks/stripe",
            content=body,
            headers={"stripe-signature": signature_header(body, "whsec_test")},
        )
        assert r.json()["outcome"] == "paid"
        assert c.get("/billing/summary").json()["plan"]["code"] == "growth"
        # the fake provider is off when stripe is configured
        assert c.post("/billing/webhooks/fake", content=b"{}").status_code == 404
    finally:
        override_provider("stripe", None)
