"""Renewal invoices, the fake provider in production, the `account` block on /auth/me, and the
migration that marks companies created before the onboarding wizard as already onboarded."""

import os
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select, text, update

from app.billing.providers import ProviderError, ProviderNotConfigured, get_provider, override_provider
from app.billing.service import create_renewal_invoices
from app.config import get_settings
from app.db import SessionLocal, get_engine
from app.mailer import fake_outbox
from app.models import Invoice, Subscription
from tests.helpers import make_org
from tests.phase5 import signup, signup_verified

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _paid(c, plan="starter", interval="month") -> str:
    inv = c.post("/billing/checkout", json={"plan_code": plan, "interval": interval}).json()["invoice_id"]
    assert c.post("/billing/fake-pay", json={"invoice_id": inv}).json()["outcome"] == "paid"
    return c.get("/auth/me").json()["org"]["id"]


def _set_period_end(org_id, when):
    with SessionLocal() as db:
        db.execute(update(Subscription).where(Subscription.org_id == org_id).values(current_period_end=when))
        db.commit()


def _renew(**kw):
    with SessionLocal() as db:
        out = create_renewal_invoices(db, **kw)
        db.commit()
        return out


def _invoices(org_id):
    with SessionLocal() as db:
        return (
            db.execute(select(Invoice).where(Invoice.org_id == org_id).order_by(Invoice.created_at))
            .scalars()
            .all()
        )


def test_renewal_invoice_created_once_per_period_and_emailed():
    c = signup_verified("r@x.sa", "R", locale="en")
    org_id = _paid(c)
    end = datetime.now(UTC) + timedelta(days=3)
    _set_period_end(org_id, end)
    fake_outbox().clear()

    assert _renew() == {"created": 1, "skipped": 0, "failed": 0}
    invs = _invoices(org_id)
    assert len(invs) == 2
    new = invs[-1]
    assert new.status == "open" and new.subtotal == 29900 and new.vat == 4485 and new.total == 34385
    assert abs((new.period_start - end).total_seconds()) < 1
    assert new.period_end.month != new.period_start.month or new.period_end.year != new.period_start.year
    assert new.checkout_url and "/en/billing?checkout=success" in new.checkout_url
    mails = [m for m in fake_outbox().outbox if m.meta.get("kind") == "renewal"]
    assert len(mails) == 1 and mails[0].to == "r@x.sa" and new.checkout_url in mails[0].text

    # Running again (same day or next day) never makes a second invoice for the same period.
    assert _renew() == {"created": 0, "skipped": 1, "failed": 0}
    assert len(_invoices(org_id)) == 2

    # Paying it extends the plan by one period from the old end.
    assert c.post("/billing/fake-pay", json={"invoice_id": str(new.id)}).json()["outcome"] == "paid"
    with SessionLocal() as db:
        sub = db.execute(select(Subscription).where(Subscription.org_id == org_id)).scalar_one()
        assert sub.current_period_end > end + timedelta(days=27)
    assert _renew()["created"] == 0  # next period is far away now


def test_renewal_skips_trials_cancellations_far_periods_and_paid_ahead():
    trial, _ = signup("t@x.sa", "T")  # trialing: no renewal
    far = signup_verified("f@x.sa", "F")
    far_id = _paid(far)  # ends in ~1 month: outside the 7-day window
    canc = signup_verified("c@x.sa", "C")
    canc_id = _paid(canc)
    _set_period_end(canc_id, datetime.now(UTC) + timedelta(days=2))
    assert canc.post("/billing/cancel").status_code == 200
    ahead = signup_verified("a@x.sa", "A")
    ahead_id = _paid(ahead)
    _set_period_end(ahead_id, datetime.now(UTC) + timedelta(days=2))
    # The owner already opened next period's invoice from the billing screen.
    ahead.post("/billing/checkout", json={"plan_code": "starter"})

    out = _renew()
    assert out["created"] == 0 and out["failed"] == 0
    assert len(_invoices(far_id)) == 1 and len(_invoices(canc_id)) == 1 and len(_invoices(ahead_id)) == 2
    assert trial.get("/auth/me").json()["account"]["subscription_status"] == "trialing"


def test_failed_renewal_invoice_does_not_block_a_new_link_and_provider_errors_are_counted():
    c = signup_verified("p@x.sa", "P")
    org_id = _paid(c)
    _set_period_end(org_id, datetime.now(UTC) + timedelta(days=1))
    assert _renew()["created"] == 1
    inv = _invoices(org_id)[-1]
    c.post("/billing/fake-pay", json={"invoice_id": str(inv.id), "outcome": "failed"})
    assert _renew()["created"] == 1  # a fresh payment link the next run

    class Broken:
        name = "fake"

        def create_checkout(self, req):
            raise ProviderError("down")

    _set_period_end(org_id, datetime.now(UTC) + timedelta(days=1))
    with SessionLocal() as db:  # make room for another attempt
        db.execute(
            update(Invoice).where(Invoice.org_id == org_id, Invoice.status == "open").values(status="void")
        )
        db.commit()
    override_provider("fake", Broken())
    try:
        assert _renew() == {"created": 0, "skipped": 0, "failed": 1}
    finally:
        override_provider("fake", None)
    assert all(i.status != "open" for i in _invoices(org_id))  # nothing half-made was kept


def test_cli_billing_renew(capsys):
    from app.cli import main

    assert main(["billing-renew"]) == 0
    assert "billing renewals" in capsys.readouterr().out


def test_fake_provider_refused_in_production(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    with pytest.raises(ProviderNotConfigured):
        get_provider("fake")
    with pytest.raises(ProviderNotConfigured):
        get_provider()  # BILLING_PROVIDER=fake in tests
    monkeypatch.setattr(s, "app_env", "test")
    assert get_provider().name == "fake"


def test_me_has_account_block_for_banners():
    c, r = signup("me@x.sa", "Me", sector="")
    acc = r.json()["account"]
    assert acc["subscription_status"] == "trialing" and acc["plan_code"] == "trial"
    assert acc["trial_days_left"] == 14 and acc["email_verified"] is False
    assert acc["needs_onboarding"] is True and acc["onboarding_step"] == "sector"
    c.post("/onboarding/sector", json={"sector": "clinic"})
    c.post("/onboarding/complete")
    acc = c.get("/auth/me").json()["account"]
    assert acc["needs_onboarding"] is False and acc["onboarding_step"] == "done"
    # Companies created by the platform owner have no subscription: no limits, status "none".
    make_org("Admin made", "adm@x.sa")
    from tests.helpers import login

    acc = login("adm@x.sa").get("/auth/me").json()["account"]
    assert acc["subscription_status"] == "none" and acc["plan_code"] is None


def test_migration_marks_existing_companies_onboarded():
    cfg = Config(os.path.join(API_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(API_DIR, "alembic"))
    script = ScriptDirectory.from_config(cfg)
    p5 = script.get_revision("p5_0001")
    before = p5.down_revision
    try:
        command.downgrade(cfg, before)
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO orgs (id, name, slug, locale, timezone, is_active, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), 'Old Co', 'old-co', 'ar', 'Asia/Riyadh', true, now(), now())"
                )
            )
        command.upgrade(cfg, "p5_0001")
        with get_engine().begin() as conn:
            row = conn.execute(
                text("SELECT onboarding_completed_at, onboarding FROM orgs WHERE slug='old-co'")
            ).one()
        assert row[0] is not None and row[1]["step"] == "done"
    finally:
        command.upgrade(cfg, "head")


def test_admin_made_accounts_are_verified_and_cli_platform_org_skips_wizard(monkeypatch):
    from app.cli import main
    from tests.helpers import login

    make_org("By admin", "adm2@x.sa")
    assert login("adm2@x.sa").get("/auth/me").json()["account"]["email_verified"] is True
    monkeypatch.setenv("NIDA_OWNER_PASSWORD", "platform pass 123")
    assert main(["create-platform-owner", "--email", "boss@x.sa", "--org", "HQ"]) == 0
    acc = login("boss@x.sa", "platform pass 123").get("/auth/me").json()["account"]
    assert acc["needs_onboarding"] is False and acc["email_verified"] is True


def test_two_payment_links_for_the_same_days_never_lose_paid_time():
    c = signup_verified("two@x.sa", "Two")
    a = c.post("/billing/checkout", json={"plan_code": "growth"}).json()["invoice_id"]
    b = c.post("/billing/checkout", json={"plan_code": "growth"}).json()["invoice_id"]
    assert c.post("/billing/fake-pay", json={"invoice_id": b}).json()["outcome"] == "paid"
    statuses = {i["id"]: i["status"] for i in c.get("/billing/invoices").json()}
    assert statuses[a] == "void" and statuses[b] == "paid"  # the other unpaid link is voided
    end1 = datetime.fromisoformat(c.get("/billing/summary").json()["current_period_end"])
    # The customer still pays the old link at the provider: they get another period, not nothing.
    assert c.post("/billing/fake-pay", json={"invoice_id": a}).json()["outcome"] == "paid"
    end2 = datetime.fromisoformat(c.get("/billing/summary").json()["current_period_end"])
    assert 27 <= (end2 - end1).days <= 31
