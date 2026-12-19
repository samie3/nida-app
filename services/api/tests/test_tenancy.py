"""Proof that one company can never read or change another company's data.

Two layers are tested:
  * the ORM guard (app/tenancy.py) that every request session uses, and
  * real HTTP endpoints called with org A's login against org B's ids.
More endpoint-level isolation checks live next to each feature's tests.
"""

import pytest
from sqlalchemy import delete, func, select, update

from app.db import SessionLocal
from app.models import FeatureFlag, PipelineStage, Role, User
from app.tenancy import TenantViolation, scope_session
from tests.helpers import add_user, login, make_org


@pytest.fixture
def two_orgs():
    a_org, a_user = make_org("Org A", "owner@a.com")
    b_org, b_user = make_org("Org B", "owner@b.com")
    return a_org, a_user, b_org, b_user


def test_scoped_session_only_sees_own_rows(two_orgs):
    a_org, a_user, b_org, b_user = two_orgs
    with scope_session(SessionLocal(), a_org) as db:
        emails = db.execute(select(User.email)).scalars().all()
        assert emails == ["owner@a.com"]
        assert db.get(User, b_user) is None  # primary-key lookup is filtered too
        assert db.execute(select(func.count()).select_from(FeatureFlag)).scalar_one() == len(
            db.execute(select(FeatureFlag).where(FeatureFlag.org_id == a_org)).scalars().all()
        )
        # Even an explicit filter for org B returns nothing.
        assert db.execute(select(PipelineStage).where(PipelineStage.org_id == b_org)).first() is None


def test_bulk_update_and_delete_cannot_touch_other_org(two_orgs):
    a_org, _, b_org, _ = two_orgs
    with scope_session(SessionLocal(), a_org) as db:
        db.execute(update(FeatureFlag).values(enabled=True))
        db.execute(delete(PipelineStage))
        db.commit()
    with SessionLocal() as raw:
        b_flags = raw.execute(select(FeatureFlag).where(FeatureFlag.org_id == b_org)).scalars().all()
        assert any(not f.enabled for f in b_flags), "org B flags must be untouched"
        assert raw.execute(select(func.count()).where(PipelineStage.org_id == b_org)).scalar_one() > 0
        assert raw.execute(select(func.count()).where(PipelineStage.org_id == a_org)).scalar_one() == 0


def test_cannot_insert_into_other_org(two_orgs):
    a_org, _, b_org, _ = two_orgs
    with scope_session(SessionLocal(), a_org) as db:
        db.add(PipelineStage(org_id=b_org, key="x", name="x"))
        with pytest.raises(TenantViolation):
            db.flush()


def test_new_rows_get_current_org_automatically(two_orgs):
    a_org, *_ = two_orgs
    with scope_session(SessionLocal(), a_org) as db:
        stage = PipelineStage(key="custom", name="Custom")
        db.add(stage)
        db.flush()
        assert stage.org_id == a_org


def test_cannot_move_row_to_other_org(two_orgs):
    a_org, _, b_org, _ = two_orgs
    with scope_session(SessionLocal(), a_org) as db:
        stage = db.execute(select(PipelineStage)).scalars().first()
        stage.org_id = b_org
        with pytest.raises(TenantViolation):
            db.flush()


def test_api_org_a_cannot_read_or_modify_org_b(two_orgs):
    a_org, _, b_org, b_user = two_orgs
    b_agent = add_user(b_org, "agent@b.com", Role.agent)
    a = login("owner@a.com")
    b = login("owner@b.com")

    # Read: A's lists contain only A's users.
    assert {u["email"] for u in a.get("/users").json()} == {"owner@a.com"}
    # Modify: A cannot change B's users (looks like "not found", no data leak).
    r = a.patch(f"/users/{b_agent}", json={"role": "viewer", "is_active": False})
    assert r.status_code == 404
    assert login("agent@b.com").get("/auth/me").status_code == 200

    # Feature switches are per org.
    assert a.put("/settings/features/dialect_mirror", json={"enabled": True}).status_code == 200
    b_flags = {f["key"]: f["enabled"] for f in b.get("/settings/features").json()}
    assert b_flags["dialect_mirror"] is False

    # Audit log shows only own events.
    assert all(e["user_email"] in (None, "owner@a.com") for e in a.get("/settings/audit").json())
    # Settings org is own org.
    assert a.get("/settings/org").json()["id"] == str(a_org)


def test_forged_cookie_for_other_org_rejected(two_orgs):
    """A token claiming org B for a user of org A is refused."""
    from app.security import create_session_token

    a_org, a_user, b_org, _ = two_orgs
    c = login("owner@a.com")
    c.cookies.clear()  # replace (not add beside) the real session cookie
    c.cookies.set("nida_session", create_session_token(a_user, b_org, 0))
    assert c.get("/auth/me").status_code == 401
