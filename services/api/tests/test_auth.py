from app.routers.auth import ip_limiter, login_limiter
from app.security import hash_password, verify_password
from tests.helpers import PASSWORD, login, make_org


def setup_function():
    login_limiter.clear()
    ip_limiter.clear()


def test_password_hashing_is_argon2_and_verifies():
    h = hash_password("a long password 123")
    assert h.startswith("$argon2id$")
    assert verify_password("a long password 123", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)


def test_first_run_setup_then_closed(client):
    assert client.get("/auth/status").json() == {"needs_setup": True}
    body = {
        "org_name": "Clinic A",
        "full_name": "Sam",
        "email": "Sam@Example.com",
        "password": "0123456789ab",
    }
    r = client.post("/auth/setup", json=body)
    assert r.status_code == 201, r.text
    me = r.json()
    assert me["user"]["email"] == "sam@example.com"
    assert me["user"]["role"] == "owner" and me["user"]["is_platform_owner"] is True
    # Cookie is httpOnly + SameSite
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert client.get("/auth/me").status_code == 200
    assert client.get("/auth/status").json() == {"needs_setup": False}
    assert (
        client.post("/auth/setup", json=body | {"email": "x@example.com"}).json()["detail"] == "setup_closed"
    )


def test_setup_rejects_weak_password(client):
    r = client.post(
        "/auth/setup", json={"org_name": "A", "full_name": "B", "email": "a@b.co", "password": "short"}
    )
    assert r.status_code == 422


def test_login_logout_and_me(client):
    make_org("Org A", "a@example.com")
    assert client.get("/auth/me").status_code == 401
    r = client.post("/auth/login", json={"email": "A@example.com", "password": PASSWORD})
    assert r.status_code == 200
    assert client.get("/auth/me").json()["org"]["name"] == "Org A"
    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401


def test_wrong_password_is_generic(client):
    make_org("Org A", "a@example.com")
    r1 = client.post("/auth/login", json={"email": "a@example.com", "password": "nope"})
    r2 = client.post("/auth/login", json={"email": "nobody@example.com", "password": "nope"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json() == {"detail": "invalid_credentials"}


def test_login_rate_limited(client):
    make_org("Org A", "a@example.com")
    for _ in range(5):
        client.post("/auth/login", json={"email": "a@example.com", "password": "bad"})
    r = client.post("/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited"


def test_tampered_cookie_rejected(client):
    make_org("Org A", "a@example.com")
    c = login("a@example.com")
    token = c.cookies.get("nida_session")
    c.cookies.clear()  # replace (not add beside) the real session cookie
    c.cookies.set("nida_session", token[:-3] + ("abc" if not token.endswith("abc") else "xyz"))
    assert c.get("/auth/me").status_code == 401


def test_change_password_invalidates_old_sessions():
    make_org("Org A", "a@example.com")
    c1 = login("a@example.com")
    c2 = login("a@example.com")
    r = c1.post("/auth/change-password", json={"current_password": PASSWORD, "password": "new password 123"})
    assert r.status_code == 204
    assert c1.get("/auth/me").status_code == 200  # this session got a fresh cookie
    assert c2.get("/auth/me").status_code == 401  # other sessions are signed out


def test_cli_creates_platform_owner(monkeypatch):
    from app.cli import main

    monkeypatch.setenv("NIDA_OWNER_PASSWORD", "cli password 123")
    assert main(["create-platform-owner", "--email", "Owner@Nida.sa", "--org", "Nida HQ"]) == 0
    c = login("owner@nida.sa", "cli password 123")
    assert c.get("/auth/me").json()["user"]["is_platform_owner"] is True
