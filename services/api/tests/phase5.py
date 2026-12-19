"""Helpers for Phase 5 tests (sign-up, billing, owner console)."""

import re

from fastapi.testclient import TestClient

from app.mailer import fake_outbox
from app.main import create_app

PW = "correct horse battery"


def signup(email: str, org: str = "Clinic A", sector: str = "clinic", locale: str = "ar", **extra):
    c = TestClient(create_app())
    body = {
        "org_name": org,
        "full_name": org + " owner",
        "email": email,
        "password": PW,
        "sector": sector,
        "locale": locale,
        "accept_terms": True,
    } | extra
    r = c.post("/auth/signup", json=body)
    return c, r


def verify_link_token(email: str) -> str:
    mails = [m for m in fake_outbox().outbox if m.to == email]
    assert mails, f"no email sent to {email}"
    m = re.search(r"token=([A-Za-z0-9_\-]+)", mails[-1].text)
    assert m
    return m.group(1)


def signup_verified(email: str, org: str = "Clinic A", **kw) -> TestClient:
    c, r = signup(email, org, **kw)
    assert r.status_code == 201, r.text
    assert c.post("/auth/verify-email", json={"token": verify_link_token(email)}).status_code == 200
    return c
