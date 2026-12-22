"""The 2026-12-22 add-on routers (call intelligence, inbox, social, care, A/B, call controls, add-ons, ops)
need a signed-in user: reads for any role, changes for admins (call rules: agents and up)."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import Role
from tests.helpers import add_user, login, make_org

READS = [
    "/call-intelligence/settings",
    "/api/call-intelligence/status",
    "/call-intelligence/onboarding/status",
    "/api/v1/social-outreach/settings",
    "/api/v1/customer-care/settings",
    "/api/v1/system/health",
    "/api/v1/inbox/threads",
    "/api/v1/ab-testing/status",
    "/api/v1/call-controls/status",
    "/api/v1/voice-clone/voices",
    "/api/addons/alerts",
    "/api/addons/modems",
]
WRITES = [
    "/call-intelligence/settings",
    "/api/call-intelligence/settings",
    "/api/v1/social-outreach/settings",
    "/api/v1/customer-care/settings",
    "/api/v1/system/self-heal",
    "/api/v1/inbox/reply",
    "/api/v1/inbox/email-test",
    "/api/v1/ab-testing/reset",
    "/api/v1/call-controls/transfer",
    "/api/addons/alerts",
    "/api/addons/modems",
]


@pytest.mark.parametrize("path", READS)
def test_reads_need_sign_in(path):
    assert TestClient(create_app()).get(path).status_code == 401


@pytest.mark.parametrize("path", WRITES)
def test_changes_need_sign_in(path):
    assert TestClient(create_app()).post(path, json={}).status_code == 401


def test_roles():
    org_id, _ = make_org("Org A", "a@x.sa")
    add_user(org_id, "viewer@x.sa", Role.viewer)
    add_user(org_id, "agent@x.sa", Role.agent)
    viewer = login("viewer@x.sa")
    agent = login("agent@x.sa")
    assert viewer.get("/call-intelligence/settings").status_code == 200
    assert viewer.post("/call-intelligence/settings", json={}).status_code == 403
    assert viewer.post("/api/v1/system/self-heal", json={}).status_code == 403
    # Agents edit call rules from the Calls screen, but not company-wide add-ons.
    assert agent.post("/api/v1/inbox/email-test", json={}).status_code == 403
    assert agent.post("/api/v1/ab-testing/reset", json={}).status_code == 403


def test_onboarding_counts_are_this_company_only():
    make_org("Org A", "a@x.sa")
    make_org("Org B", "b@x.sa")
    b = login("b@x.sa")
    assert b.post("/contacts", json={"full_name": "Lead", "phone": "0500000001"}).status_code in (200, 201)
    a = login("a@x.sa")
    assert a.get("/call-intelligence/onboarding/status").json()["counts"]["contacts"] == 0
    assert b.get("/call-intelligence/onboarding/status").json()["counts"]["contacts"] == 1
