"""Platform-wide Google OAuth client: the owner sets it once in the console, companies just press Connect."""

from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.google import oauth
from app.google.client import fake_google
from app.models import PlatformSetting
from tests.google_helpers import CLIENT_ID, CLIENT_SECRET, connect
from tests.helpers import add_user, login, make_org

OTHER_ID = "999999-zyxwvu.apps.googleusercontent.com"


@pytest.fixture
def fake_g():
    return fake_google(reset=True)


@pytest.fixture
def root():
    make_org("Platform", "root@nida.sa", platform_owner=True)
    return login("root@nida.sa")


def _set_platform(root, cid=CLIENT_ID, secret=CLIENT_SECRET):
    r = root.put("/platform/settings/google", json={"client_id": cid, "client_secret": secret})
    assert r.status_code == 200, r.text
    return r.json()


def test_owner_sets_the_client_once_secret_encrypted_and_never_returned(root):
    s = root.get("/platform/settings/google").json()
    assert s["configured"] is False and s["source"] == ""
    assert s["redirect_uris"] and s["redirect_uris"][0].endswith("/api/google/oauth/callback")
    out = _set_platform(root)
    assert out["configured"] and out["source"] == "console" and out["client_id"] == CLIENT_ID
    assert CLIENT_SECRET not in str(out)
    with SessionLocal() as db:
        row = db.execute(select(PlatformSetting)).scalar_one()
        assert row.encrypted_secret and CLIENT_SECRET not in row.encrypted_secret
    # Changing only the id keeps the saved secret.
    out = root.put("/platform/settings/google", json={"client_id": OTHER_ID}).json()
    assert out["client_id"] == OTHER_ID
    with SessionLocal() as db:
        assert oauth.platform_client(db) == (OTHER_ID, CLIENT_SECRET, "console")


def test_bad_values_and_missing_secret_are_refused(root):
    assert (
        root.put("/platform/settings/google", json={"client_id": "nope-not-a-client-id-xx"}).status_code
        == 422
    )
    r = root.put("/platform/settings/google", json={"client_id": CLIENT_ID})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_google_client_secret"


def test_only_the_platform_owner_reaches_the_setting():
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    assert c.get("/platform/settings/google").status_code == 403
    r = c.put("/platform/settings/google", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert r.status_code == 403
    assert c.delete("/platform/settings/google").status_code == 403


def test_company_sees_one_connect_button_with_the_platform_client(root, fake_g):
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    s = c.get("/google/status").json()
    assert not s["configured"] and not s["platform_ready"] and not s["can_set_platform"]
    assert (
        c.post("/google/connect", json={"features": ["calendar"]}).json()["detail"] == "google_not_configured"
    )
    assert root.get("/google/status").json()["can_set_platform"] is True

    _set_platform(root)
    s = c.get("/google/status").json()
    assert s["configured"] and s["platform_ready"] and s["uses_platform_client"] and not s["own_client"]
    url = c.post("/google/connect", json={"features": ["calendar", "gmail"], "locale": "ar"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == [CLIENT_ID]
    r = c.get(f"/google/oauth/callback?state={q['state'][0]}&code=good-code", follow_redirects=False)
    assert r.status_code == 303 and "google=connected" in r.headers["location"]
    assert c.get("/google/status").json()["status"] == "connected"
    assert root.get("/platform/settings/google").json()["companies_connected"] == 1


def test_console_client_wins_over_env_and_env_is_the_fallback(root, monkeypatch):
    monkeypatch.setattr(get_settings(), "google_client_id", OTHER_ID)
    monkeypatch.setattr(get_settings(), "google_client_secret", "env-secret-value-123")
    s = root.get("/platform/settings/google").json()
    assert s["source"] == "env" and s["client_id"] == OTHER_ID and s["from_env"]
    assert _set_platform(root)["source"] == "console"
    out = root.delete("/platform/settings/google").json()
    assert out["source"] == "env" and out["client_id"] == OTHER_ID


def test_company_own_client_stays_an_advanced_fallback(root, fake_g):
    _set_platform(root, cid=OTHER_ID)
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    r = connect(c, ["calendar"])  # saves the company's own client first
    assert "google=connected" in r.headers["location"]
    s = c.get("/google/status").json()
    assert s["own_client"] and not s["uses_platform_client"]
    url = c.post("/google/connect", json={"features": ["calendar"]}).json()["url"]
    assert parse_qs(urlparse(url).query)["client_id"] == [CLIENT_ID]
    # Removing the own client falls back to the platform client.
    assert c.delete("/google/client").status_code == 204
    url = c.post("/google/connect", json={"features": ["calendar"]}).json()["url"]
    assert parse_qs(urlparse(url).query)["client_id"] == [OTHER_ID]


def test_admin_can_connect_but_viewer_cannot(root, fake_g):
    _set_platform(root)
    org_id, _ = make_org("Acme", "owner@acme.com")
    from app.models import Role

    add_user(org_id, "v@acme.com", Role.viewer)
    v = login("v@acme.com")
    assert v.get("/google/status").json()["configured"] is True
    assert v.post("/google/connect", json={"features": ["calendar"]}).status_code == 403
