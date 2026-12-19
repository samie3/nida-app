"""Helpers for Google Workspace tests: a company connected to the in-memory FakeGoogle."""

from urllib.parse import parse_qs, urlparse

from tests.helpers import login, make_org

CLIENT_ID = "1234567890-abcdefghijklmnop.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-test-secret-value"
ALL = ["calendar", "gmail", "contacts", "sheets", "drive"]


def connect(client, features=None, code="good-code"):
    """Save the OAuth client, press Connect, and come back from Google with `code`."""
    r = client.put("/google/client", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert r.status_code == 200, r.text
    r = client.post("/google/connect", json={"features": features or ALL, "locale": "en"})
    assert r.status_code == 200, r.text
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    return client.get(f"/google/oauth/callback?state={state}&code={code}", follow_redirects=False)


def connected_org(name="Acme", email="owner@acme.com", features=None):
    org_id, _ = make_org(name, email)
    c = login(email)
    r = connect(c, features)
    assert r.status_code == 303 and "google=connected" in r.headers["location"], r.headers.get("location")
    return org_id, c
