"""Test helpers: create companies/users directly and log in with separate clients."""

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import create_app
from app.models import Role
from app.provisioning import create_org, create_user

PASSWORD = "correct horse battery"


def make_org(name: str, email: str, role: Role = Role.owner, platform_owner: bool = False):
    with SessionLocal() as db:
        org = create_org(db, name=name)
        user = create_user(
            db,
            org=org,
            email=email,
            password=PASSWORD,
            full_name=name + " user",
            role=role,
            platform_owner=platform_owner,
        )
        db.commit()
        return org.id, user.id


def add_user(org_id, email: str, role: Role):
    from app.models import Org

    with SessionLocal() as db:
        org = db.get(Org, org_id)
        user = create_user(db, org=org, email=email, password=PASSWORD, role=role)
        db.commit()
        return user.id


def login(email: str, password: str = PASSWORD) -> TestClient:
    client = TestClient(create_app())
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return client
