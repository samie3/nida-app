"""Self-serve sign-up: isolated org + owner, trial, verification email, onboarding templates."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.db import SessionLocal
from app.mailer import fake_outbox
from app.models import EmailToken, Org, ProductService, Subscription, User
from tests.helpers import login, make_org
from tests.phase5 import PW, signup, signup_verified, verify_link_token


def test_signup_creates_isolated_org_owner_and_trial():
    a, r = signup("owner@clinic-a.sa", "Clinic A")
    assert r.status_code == 201, r.text
    me = r.json()
    assert me["user"]["role"] == "owner"
    assert me["user"]["is_platform_owner"] is False
    assert me["user"]["email_verified_at"] is None
    assert me["org"]["sector"] == "clinic"
    # session cookie works immediately
    assert a.get("/auth/me").json()["org"]["name"] == "Clinic A"
    b, r2 = signup("owner@shop-b.sa", "Shop B", sector="ecommerce")
    assert r2.status_code == 201
    assert r2.json()["org"]["id"] != me["org"]["id"]
    # trial subscription on each org
    s = a.get("/billing/summary").json()
    assert s["status"] == "trialing" and s["plan"]["code"] == "trial"
    assert 13 <= s["trial_days_left"] <= 14
    # each sees only its own team
    assert [u["email"] for u in a.get("/users").json()] == ["owner@clinic-a.sa"]
    assert [u["email"] for u in b.get("/users").json()] == ["owner@shop-b.sa"]
    with SessionLocal() as db:
        assert db.execute(select(Subscription)).scalars().all().__len__() == 2


def test_signup_never_grants_platform_owner_even_if_asked():
    _, r = signup("sneaky@x.sa", "X", is_platform_owner=True, role="admin")
    assert r.status_code == 201
    assert r.json()["user"]["is_platform_owner"] is False
    with SessionLocal() as db:
        assert db.execute(select(User.is_platform_owner)).scalar_one() is False


def test_signup_validation_and_duplicates():
    _, r = signup("dup@x.sa", "X")
    assert r.status_code == 201
    _, r = signup("DUP@x.sa", "Y")
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"
    _, r = signup("t@x.sa", "X", accept_terms=False)
    assert r.status_code == 422
    _, r = signup("s@x.sa", "X", sector="casino")
    assert r.status_code == 422
    _, r = signup("short@x.sa", "X", password="short")
    assert r.status_code == 422
    _, r = signup("bot@x.sa", "X", website="http://spam")
    assert r.status_code == 422
    with SessionLocal() as db:
        assert len(db.execute(select(Org)).scalars().all()) == 1


def test_signup_rate_limited_per_ip():
    codes = [signup(f"u{i}@x.sa", f"Org {i}")[1].status_code for i in range(7)]
    assert codes[:5] == [201] * 5
    assert codes[5:] == [429, 429]


def test_email_verification_flow():
    c, _ = signup("v@x.sa", "V", locale="en")
    mails = fake_outbox().outbox
    assert len(mails) == 1 and mails[0].to == "v@x.sa"
    assert "/en/verify-email?token=" in mails[0].text
    with SessionLocal() as db:  # only the hash is stored
        stored = db.execute(select(EmailToken.token_hash)).scalar_one()
    token = verify_link_token("v@x.sa")
    assert token not in stored and len(stored) == 64
    assert c.post("/auth/verify-email", json={"token": "x" * 40}).status_code == 400
    r = c.post("/auth/verify-email", json={"token": token})
    assert r.status_code == 200 and r.json()["already"] is False
    assert c.get("/auth/me").json()["user"]["email_verified_at"] is not None
    # second use is harmless
    assert c.post("/auth/verify-email", json={"token": token}).json()["already"] is True
    assert c.post("/auth/resend-verification").status_code == 409


def test_expired_and_replaced_tokens_fail():
    c, _ = signup("e@x.sa", "E")
    first = verify_link_token("e@x.sa")
    assert c.post("/auth/resend-verification").status_code == 204
    second = verify_link_token("e@x.sa")
    assert first != second
    assert c.post("/auth/verify-email", json={"token": first}).json()["detail"] == "invalid_token"
    with SessionLocal() as db:
        db.execute(update(EmailToken).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()
    assert c.post("/auth/verify-email", json={"token": second}).json()["detail"] == "token_expired"


def test_onboarding_sector_template_prefills_workspace_and_swaps_cleanly():
    c, _ = signup("o@x.sa", "O", sector="", locale="en")
    st = c.get("/onboarding").json()
    assert st["step"] == "sector" and st["services"] == [] and len(st["sectors"]) >= 8
    st = c.post("/onboarding/sector", json={"sector": "clinic"}).json()
    assert st["sector"] == "clinic" and len(st["services"]) == 3
    assert any(s["faqs"] > 0 for s in st["services"])
    assert {i["kind"] for i in st["instructions"]} >= {"goal", "must_say", "must_not_say"}
    # an item the owner added is kept when switching template
    assert c.post("/workspace/products", json={"name": "My own service"}).status_code in (200, 201)
    st = c.post("/onboarding/sector", json={"sector": "restaurant"}).json()
    names = [s["name"] for s in st["services"]]
    assert "My own service" in names and "Table booking" in names and "General consultation" not in names
    assert c.get("/workspace/profile").json()["sector"] == "restaurant"
    st = c.put(
        "/onboarding/business", json={"name": "O Grill", "city": "Riyadh", "phone": "0500000000"}
    ).json()
    assert st["business"]["name"] == "O Grill" and st["business"]["city"] == "Riyadh"
    st = c.post("/onboarding/complete").json()
    assert st["completed"] is True
    assert c.get("/auth/me").json()["org"]["onboarding_completed_at"] is not None


def test_onboarding_template_is_arabic_for_arabic_orgs_and_isolated():
    a = signup_verified("ar@x.sa", "A")
    b = signup_verified("b@x.sa", "B", sector="")  # no sector: no examples
    a.post("/onboarding/sector", json={"sector": "clinic"})
    names = [s["name"] for s in a.get("/onboarding").json()["services"]]
    assert "كشف عام" in names
    assert b.get("/onboarding").json()["services"] == []
    with SessionLocal() as db:
        orgs = {o.name: o.id for o in db.execute(select(Org)).scalars()}
        owners = {p.org_id for p in db.execute(select(ProductService)).scalars()}
    assert owners == {orgs["A"]}


def test_onboarding_needs_admin():
    from app.models import Role
    from tests.helpers import add_user

    org_id, _ = make_org("Org A", "owner@a.com")
    add_user(org_id, "agent@a.com", Role.agent)
    agent = login("agent@a.com")
    assert agent.get("/onboarding").status_code == 200
    assert agent.post("/onboarding/sector", json={"sector": "clinic"}).status_code == 403


def test_suspended_org_cannot_sign_in_with_clear_message():
    signup("s@x.sa", "S")
    with SessionLocal() as db:
        db.execute(update(Org).values(is_active=False))
        db.commit()
    from fastapi.testclient import TestClient

    from app.main import create_app

    c = TestClient(create_app())
    r = c.post("/auth/login", json={"email": "s@x.sa", "password": PW})
    assert r.status_code == 403 and r.json()["detail"] == "org_suspended"
    r = c.post("/auth/login", json={"email": "s@x.sa", "password": "wrong password!!"})
    assert r.status_code == 401


def test_sector_chosen_at_signup_prefills_workspace():
    c, r = signup("pre@x.sa", "Pre", sector="restaurant", locale="en")
    assert r.status_code == 201
    st = c.get("/onboarding").json()
    assert st["step"] == "business" and st["sector"] == "restaurant"
    assert len(st["services"]) > 0 and len(st["instructions"]) > 0
    # choosing another sector swaps the examples instead of piling them up
    st2 = c.post("/onboarding/sector", json={"sector": "clinic"}).json()
    assert st2["sector"] == "clinic"
    assert not {s["id"] for s in st["services"]} & {s["id"] for s in st2["services"]}
