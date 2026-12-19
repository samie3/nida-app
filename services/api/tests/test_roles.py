from app.models import Role
from tests.helpers import add_user, login, make_org


def test_viewer_cannot_change_settings():
    org_id, _ = make_org("Org A", "owner@a.com")
    add_user(org_id, "viewer@a.com", Role.viewer)
    viewer = login("viewer@a.com")
    assert viewer.get("/settings/features").status_code == 200
    r = viewer.put("/settings/features/dialect_mirror", json={"enabled": True})
    assert r.status_code == 403 and r.json()["detail"] == "insufficient_role"


def test_admin_cannot_create_owner_but_owner_can():
    org_id, _ = make_org("Org A", "owner@a.com")
    add_user(org_id, "admin@a.com", Role.admin)
    admin = login("admin@a.com")
    new = {"email": "x@a.com", "password": "0123456789ab", "role": "owner"}
    assert admin.post("/users", json=new).status_code == 403
    assert admin.post("/users", json=new | {"role": "agent"}).status_code == 201
    owner = login("owner@a.com")
    assert owner.post("/users", json=new | {"email": "y@a.com"}).status_code == 201


def test_duplicate_email_rejected():
    make_org("Org A", "owner@a.com")
    owner = login("owner@a.com")
    r = owner.post("/users", json={"email": "owner@a.com", "password": "0123456789ab", "role": "agent"})
    assert r.status_code == 409


def test_deactivated_user_is_signed_out():
    org_id, _ = make_org("Org A", "owner@a.com")
    uid = add_user(org_id, "agent@a.com", Role.agent)
    agent = login("agent@a.com")
    owner = login("owner@a.com")
    assert owner.patch(f"/users/{uid}", json={"is_active": False}).status_code == 200
    assert agent.get("/auth/me").status_code == 401


def test_only_platform_owner_creates_orgs():
    make_org("Org A", "owner@a.com")
    make_org("Platform", "root@nida.sa", platform_owner=True)
    body = {"name": "Org B", "owner_email": "b@b.com", "password": "0123456789ab"}
    assert login("owner@a.com").post("/platform/orgs", json=body).status_code == 403
    root = login("root@nida.sa")
    assert root.post("/platform/orgs", json=body).status_code == 201
    assert {o["name"] for o in root.get("/platform/orgs").json()} == {"Org A", "Platform", "Org B"}
    assert login("b@b.com", "0123456789ab").get("/auth/me").json()["org"]["name"] == "Org B"


def test_default_feature_flags():
    make_org("Org A", "owner@a.com")
    flags = {f["key"]: f["enabled"] for f in login("owner@a.com").get("/settings/features").json()}
    assert flags["dialect_mirror"] is False
    assert flags["ai_disclosure"] is True


def test_org_settings_validate_timezone():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    assert (
        c.patch("/settings/org", json={"timezone": "Asia/Riyadh", "name": "New name"}).json()["name"]
        == "New name"
    )
    assert c.patch("/settings/org", json={"timezone": "Mars/Base"}).status_code == 422
