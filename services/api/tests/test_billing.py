"""Plans, server-side limits, checkout, webhooks (signatures, idempotency, amount checks), invoices."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.billing import limits
from app.billing.providers.fake import sign
from app.db import SessionLocal
from app.models import Invoice, Org, PaymentEvent, Role, Subscription, User
from tests.helpers import add_user, login, make_org
from tests.phase5 import signup, signup_verified


def _org_id(client):
    return client.get("/auth/me").json()["org"]["id"]


def _fake_webhook(client, payload: dict, secret: str | None = None, tamper=None):
    raw = json.dumps(payload).encode()
    sig = sign(raw, secret)
    if tamper:
        raw = tamper(raw)
    return client.post("/billing/webhooks/fake", content=raw, headers={"x-fake-signature": sig})


def test_public_plans_seeded_and_hide_trial():
    from fastapi.testclient import TestClient

    from app.main import create_app

    c = TestClient(create_app())
    plans = c.get("/public/plans").json()
    codes = [p["code"] for p in plans]
    assert codes == ["starter", "growth", "scale", "enterprise"]
    growth = plans[1]
    assert growth["price_monthly"] == 79900 and growth["is_featured"] is True
    assert plans[-1]["price_monthly"] is None  # contact sales
    assert c.get("/public/sectors?locale=en").json()[0] == {"key": "clinic", "name": "Clinic"}


def test_seat_limit_enforced_server_side():
    c = signup_verified("o@x.sa", "O")  # trial: 3 seats
    for i in range(2):
        r = c.post("/users", json={"email": f"a{i}@x.sa", "password": "0123456789ab", "role": "agent"})
        assert r.status_code == 201, r.text
    r = c.post("/users", json={"email": "a9@x.sa", "password": "0123456789ab", "role": "agent"})
    assert r.status_code == 402
    assert r.json()["detail"] == {"code": "plan_limit_reached", "metric": "seats", "limit": 3, "used": 3}
    # deactivating frees a seat; re-activating checks again
    uid = next(u["id"] for u in c.get("/users").json() if u["email"] == "a0@x.sa")
    assert c.patch(f"/users/{uid}", json={"is_active": False}).status_code == 200
    assert c.post("/users", json={"email": "a9@x.sa", "password": "0123456789ab"}).status_code == 201
    assert c.patch(f"/users/{uid}", json={"is_active": True}).status_code == 402


def test_minutes_and_lines_limits_and_expired_trial():
    c = signup_verified("m@x.sa", "M")  # trial: 60 minutes, 1 line
    org_id = _org_id(c)
    with SessionLocal() as db:
        limits.check(db, org_id, "minutes", 60)
        limits.record_usage(db, org_id, "minutes", 55, source="call")
        db.commit()
        limits.check(db, org_id, "minutes", 5)
        with pytest.raises(limits.LimitExceeded) as e:
            limits.check(db, org_id, "minutes", 6)
        assert (e.value.limit, e.value.used) == (60, 55)
        limits.check(db, org_id, "lines", 1)
        with pytest.raises(limits.LimitExceeded):
            limits.check(db, org_id, "lines", 2)
    assert c.get("/billing/summary").json()["usage"]["minutes"] == 55
    # trial ends -> nothing new can start, but the team can still sign in and see billing
    with SessionLocal() as db:
        db.execute(update(Subscription).values(trial_ends_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
        with pytest.raises(limits.SubscriptionInactive):
            limits.check(db, org_id, "minutes", 1)
    assert c.get("/billing/summary").json()["status"] == "expired"
    r = c.post("/users", json={"email": "z@x.sa", "password": "0123456789ab"})
    assert r.status_code == 402 and r.json()["detail"]["code"] == "subscription_inactive"


def test_registered_lines_counter_is_used():
    c = signup_verified("l@x.sa", "L")
    org_id = _org_id(c)
    original = limits._counters.get("lines")
    limits.register_counter("lines", lambda db, oid: 1)
    try:
        with SessionLocal() as db, pytest.raises(limits.LimitExceeded):
            limits.check(db, org_id, "lines", 1)
    finally:
        if original is None:
            limits._counters.pop("lines", None)
        else:
            limits.register_counter("lines", original)


def test_phone_lines_count_toward_plan_limit():
    """Trial = 1 line: the second enabled line is refused (402), a disabled one frees the slot."""
    import app.routers.lines  # noqa: F401  (registers the real counter)

    c = signup_verified("ph@x.sa", "PH")
    r1 = c.post("/lines", json={"name": "L1", "device": "quectel0"})
    assert r1.status_code == 201, r1.text
    r2 = c.post("/lines", json={"name": "L2", "device": "quectel1"})
    assert r2.status_code == 402 and r2.json()["detail"]["code"] == "plan_limit_reached"
    assert r2.json()["detail"]["metric"] == "lines"
    # a disabled second line does not count... but adding it still needs a free slot
    assert c.patch(f"/lines/{r1.json()['id']}", json={"enabled": False}).status_code == 200
    r3 = c.post("/lines", json={"name": "L2", "device": "quectel1"})
    assert r3.status_code == 201, r3.text
    # switching the first one back on would make 2 enabled lines -> refused
    r4 = c.patch(f"/lines/{r1.json()['id']}", json={"enabled": True})
    assert r4.status_code == 402 and r4.json()["detail"]["code"] == "plan_limit_reached"
    # renaming an enabled line is not a new slot
    assert c.patch(f"/lines/{r3.json()['id']}", json={"name": "Renamed"}).status_code == 200


def test_unmanaged_orgs_have_no_limits():
    org_id, _ = make_org("Internal", "i@x.sa")
    with SessionLocal() as db:
        limits.check(db, org_id, "minutes", 10_000)
        assert limits.limits_for(db, org_id) == {"minutes": None, "lines": None, "seats": None}


def test_checkout_requires_owner_and_verified_email():
    c, _ = signup("u@x.sa", "U")
    r = c.post("/billing/checkout", json={"plan_code": "growth"})
    assert r.status_code == 403 and r.json()["detail"] == "email_not_verified"
    org = _org_id(c)
    with SessionLocal() as db:
        db.execute(update(User).values(email_verified_at=datetime.now(UTC)))
        db.commit()
    add_user(org, "admin@x.sa", Role.admin)
    admin = login("admin@x.sa")
    assert admin.post("/billing/checkout", json={"plan_code": "growth"}).status_code == 403
    assert (
        c.post("/billing/checkout", json={"plan_code": "enterprise"}).json()["detail"]
        == "plan_not_purchasable"
    )
    assert c.post("/billing/checkout", json={"plan_code": "trial"}).json()["detail"] == "plan_not_purchasable"
    assert c.post("/billing/checkout", json={"plan_code": "nope"}).status_code == 404


def test_full_payment_flow_activates_plan_and_vat_invoice():
    c = signup_verified("p@x.sa", "P")
    r = c.post("/billing/checkout", json={"plan_code": "growth", "interval": "month", "locale": "en"})
    assert r.status_code == 200, r.text
    inv_id = r.json()["invoice_id"]
    assert "/en/billing?checkout=success" in r.json()["url"]
    inv = c.get(f"/billing/invoices/{inv_id}").json()
    assert (inv["subtotal"], inv["vat"], inv["total"], inv["status"]) == (79900, 11985, 91885, "open")
    payload = {"id": "evt_1", "status": "paid", "invoice_id": inv_id, "amount": 91885, "currency": "SAR"}
    r = _fake_webhook(c, payload)
    assert r.status_code == 200 and r.json()["outcome"] == "paid"
    s = c.get("/billing/summary").json()
    assert s["status"] == "active" and s["plan"]["code"] == "growth"
    assert s["limits"] == {"minutes": 1500, "lines": 4, "seats": 10}
    assert c.get(f"/billing/invoices/{inv_id}").json()["status"] == "paid"
    # same event again: no double processing
    assert _fake_webhook(c, payload).json()["outcome"] == "duplicate"
    # cancel at period end / resume
    assert c.post("/billing/cancel").json()["cancel_at_period_end"] is True
    assert c.post("/billing/resume").json()["cancel_at_period_end"] is False


def test_webhook_signature_rejects_tampering_and_wrong_secret():
    c = signup_verified("t@x.sa", "T")
    inv_id = c.post("/billing/checkout", json={"plan_code": "starter"}).json()["invoice_id"]
    total = c.get(f"/billing/invoices/{inv_id}").json()["total"]
    payload = {"id": "evt_t", "status": "paid", "invoice_id": inv_id, "amount": total, "currency": "SAR"}
    # body changed after signing
    r = _fake_webhook(c, payload, tamper=lambda raw: raw.replace(b'"paid"', b'"paid" '))
    assert r.status_code == 400 and r.json()["detail"] == "invalid_signature"
    # signed with the wrong secret
    assert _fake_webhook(c, payload, secret="attacker").status_code == 400
    # no signature at all
    raw = json.dumps(payload).encode()
    assert c.post("/billing/webhooks/fake", content=raw).status_code == 400
    # provider that isn't the configured one
    assert c.post("/billing/webhooks/stripe", content=raw).status_code == 404
    assert c.get("/billing/summary").json()["status"] == "trialing"
    with SessionLocal() as db:
        assert db.execute(select(PaymentEvent)).scalars().all() == []


def test_amount_mismatch_never_activates():
    c = signup_verified("mm@x.sa", "MM")
    inv_id = c.post("/billing/checkout", json={"plan_code": "scale"}).json()["invoice_id"]
    payload = {"id": "evt_m", "status": "paid", "invoice_id": inv_id, "amount": 100, "currency": "SAR"}
    assert _fake_webhook(c, payload).json()["outcome"] == "mismatch"
    assert c.get("/billing/summary").json()["status"] == "trialing"
    assert c.get(f"/billing/invoices/{inv_id}").json()["status"] == "open"


def test_failed_payment_marks_invoice_failed():
    c = signup_verified("f@x.sa", "F")
    inv_id = c.post("/billing/checkout", json={"plan_code": "starter"}).json()["invoice_id"]
    r = c.post("/billing/fake-pay", json={"invoice_id": inv_id, "outcome": "failed"})
    assert r.json()["outcome"] == "failed"
    inv = c.get(f"/billing/invoices/{inv_id}").json()
    assert inv["status"] == "failed" and inv["failure_reason"] == "card_declined"
    assert c.post("/billing/fake-pay", json={"invoice_id": inv_id}).json()["outcome"] == "paid"  # retry ok


def test_yearly_and_renewal_extends_period():
    c = signup_verified("y@x.sa", "Y")
    inv1 = c.post("/billing/checkout", json={"plan_code": "starter", "interval": "year"}).json()["invoice_id"]
    c.post("/billing/fake-pay", json={"invoice_id": inv1})
    end1 = datetime.fromisoformat(c.get("/billing/summary").json()["current_period_end"])
    assert 364 <= (end1 - datetime.now(UTC)).days <= 366
    inv2 = c.post("/billing/checkout", json={"plan_code": "starter", "interval": "month"}).json()[
        "invoice_id"
    ]
    c.post("/billing/fake-pay", json={"invoice_id": inv2})
    end2 = datetime.fromisoformat(c.get("/billing/summary").json()["current_period_end"])
    assert 27 <= (end2 - end1).days <= 31


def test_past_due_after_period_and_sweep():
    from app.billing.service import sweep

    c = signup_verified("pd@x.sa", "PD")
    inv = c.post("/billing/checkout", json={"plan_code": "starter"}).json()["invoice_id"]
    c.post("/billing/fake-pay", json={"invoice_id": inv})
    with SessionLocal() as db:
        db.execute(update(Subscription).values(current_period_end=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()
        assert sweep(db) == {"expired": 0, "past_due": 1, "canceled": 0}
        db.commit()
    assert c.get("/billing/summary").json()["status"] == "past_due"


def test_tenant_isolation_on_billing_tables():
    a = signup_verified("a@x.sa", "A")
    b = signup_verified("b@x.sa", "B")
    inv_a = a.post("/billing/checkout", json={"plan_code": "starter"}).json()["invoice_id"]
    b.post("/billing/checkout", json={"plan_code": "growth"})
    assert [i["id"] for i in a.get("/billing/invoices").json()] == [inv_a]
    assert len(b.get("/billing/invoices").json()) == 1
    assert b.get(f"/billing/invoices/{inv_a}").status_code == 404
    assert b.post("/billing/fake-pay", json={"invoice_id": inv_a}).status_code == 404
    # usage of A never shows up in B
    with SessionLocal() as db:
        limits.record_usage(db, _org_id(a), "minutes", 7)
        db.commit()
    assert a.get("/billing/summary").json()["usage"]["minutes"] == 7
    assert b.get("/billing/summary").json()["usage"]["minutes"] == 0
    # B's paid webhook for A's invoice id still only touches A (the event names the invoice)
    with SessionLocal() as db:
        orgs = {o.name: o.id for o in db.execute(select(Org)).scalars()}
        assert db.execute(select(Invoice.org_id).where(Invoice.id == inv_a)).scalar_one() == orgs["A"]


def test_tenant_guard_blocks_cross_org_writes_on_new_tables():
    from app.models import UsageRecord
    from app.tenancy import TenantViolation, scope_session

    a = signup_verified("ga@x.sa", "GA")
    b = signup_verified("gb@x.sa", "GB")
    with SessionLocal() as db:
        scope_session(db, _org_id_uuid(a))
        db.add(UsageRecord(org_id=_org_id_uuid(b), metric="minutes", quantity=1, period="2026-12"))
        with pytest.raises(TenantViolation):
            db.flush()
    with SessionLocal() as db:
        scope_session(db, _org_id_uuid(a))
        assert db.execute(select(Subscription)).scalars().all().__len__() == 1


def _org_id_uuid(client):
    import uuid

    return uuid.UUID(_org_id(client))


def test_internal_usage_endpoints(internal_token):
    c = signup_verified("iu@x.sa", "IU")
    org = _org_id(c)
    h = {"x-internal-token": "test-internal-token"}
    assert (
        c.post("/internal/usage", json={"org_id": org, "metric": "minutes", "quantity": 3}).status_code == 401
    )
    bad = {"x-internal-token": "nope"}
    assert (
        c.post("/internal/usage/check", json={"org_id": org, "metric": "minutes"}, headers=bad).status_code
        == 401
    )
    r = c.post("/internal/usage", json={"org_id": org, "metric": "minutes", "quantity": 58}, headers=h)
    assert r.status_code == 201 and r.json()["usage"]["minutes"] == 58
    r = c.post("/internal/usage/check", json={"org_id": org, "metric": "minutes", "adding": 3}, headers=h)
    assert r.json() == {"allowed": False, "reason": "plan_limit_reached", "limit": 60, "used": 58}
    r = c.post("/internal/usage/check", json={"org_id": org, "metric": "minutes", "adding": 2}, headers=h)
    assert r.json() == {"allowed": True}


def test_demo_request_form():
    from fastapi.testclient import TestClient

    from app.main import create_app

    c = TestClient(create_app())
    ok = {"name": "Sara", "company": "Clinic", "phone": "0500000000", "sector": "clinic"}
    assert c.post("/public/demo", json=ok).status_code == 201
    assert c.post("/public/demo", json={"name": "No contact"}).status_code == 422
    assert c.post("/public/demo", json=ok | {"website": "spam"}).json() == {"ok": True}
    codes = [c.post("/public/demo", json=ok).status_code for _ in range(4)]
    assert codes[-1] == 429


def test_internal_usage_is_off_without_a_shared_token():
    c = signup_verified("off@x.sa", "Off")
    org = _org_id(c)
    r = c.post(
        "/internal/usage",
        json={"org_id": org, "metric": "minutes", "quantity": 1},
        headers={"x-internal-token": ""},
    )
    assert r.status_code == 503 and r.json()["detail"] == "internal_api_disabled"
