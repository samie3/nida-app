"""Add-on settings are per company (Postgres `org_addon_settings`), the phone line reads the call's own
company settings, Quick Launch readiness is real, and the add-ons use the company's own name/website."""

import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.addon_scope import set_current_org
from app.calls.dialer import run_tick
from app.main import create_app
from app.models import OrgAddonSettings, Role
from tests.calls_helpers import INTERNAL, OPEN, FakeDispatcher, add_campaign, add_contacts, add_line, scoped
from tests.helpers import add_user, login, make_org


def _ci_settings(c):
    return c.get("/call-intelligence/settings").json()["settings"]


def test_call_intelligence_settings_are_per_company_and_saved_in_postgres():
    from app.routers.call_intelligence import _STORE

    a_id, _ = make_org("Org A", "a@x.sa")
    b_id, _ = make_org("Org B", "b@x.sa")
    a, b = login("a@x.sa"), login("b@x.sa")
    assert _ci_settings(a)["instant_skip_enabled"] is True  # default unchanged
    assert a.post("/call-intelligence/settings", json={"instant_skip_enabled": False}).status_code == 200
    assert _ci_settings(a)["instant_skip_enabled"] is False
    assert _ci_settings(b)["instant_skip_enabled"] is True  # the other company is untouched

    with scoped(a_id) as db:
        row = db.execute(select(OrgAddonSettings)).scalar_one()
        assert row.addon == "call_intelligence"
        assert row.data["files"]["call_intelligence_ava.json"]["settings"]["instant_skip_enabled"] is False
    with scoped(b_id) as db:
        assert db.execute(select(OrgAddonSettings)).scalar_one_or_none() is None  # B never changed it

    # Restart with the company folder gone: Postgres is the source of truth.
    shutil.rmtree(_STORE.dir_for(a_id), ignore_errors=True)
    _STORE.reset()
    assert _ci_settings(a)["instant_skip_enabled"] is False
    assert _ci_settings(b)["instant_skip_enabled"] is True


def test_secret_addon_settings_are_encrypted():
    a_id, _ = make_org("Org A", "a@x.sa")
    a = login("a@x.sa")
    assert a.post("/api/v1/inbox/settings", json={"auto_reply_enabled": False}).status_code == 200
    with scoped(a_id) as db:
        row = db.execute(
            select(OrgAddonSettings).where(OrgAddonSettings.addon == "unified_inbox")
        ).scalar_one()
        assert set(row.data) == {"enc"}


def test_other_addons_do_not_leak_between_companies():
    make_org("Org A", "a@x.sa")
    make_org("Org B", "b@x.sa")
    a, b = login("a@x.sa"), login("b@x.sa")
    before = b.get("/api/v1/call-controls/status").json()["settings"]["live_listen_enabled"]
    r = a.post("/api/v1/call-controls/settings", json={"live_listen_enabled": not before})
    assert r.status_code == 200 and r.json()["settings"]["live_listen_enabled"] is (not before)
    assert a.get("/api/v1/call-controls/status").json()["settings"]["live_listen_enabled"] is (not before)
    assert b.get("/api/v1/call-controls/status").json()["settings"]["live_listen_enabled"] is before
    assert a.post("/api/v1/leads/kb", json={"min_keep_score": 77}).status_code == 200
    assert a.get("/api/v1/leads/kb").json()["min_keep_score"] == 77
    assert b.get("/api/v1/leads/kb").json()["min_keep_score"] != 77


@pytest.mark.usefixtures("internal_token")
def test_voice_worker_context_gets_the_calls_own_company_settings(client, at):
    a_id, _ = make_org("Org A", "a@x.sa")
    make_org("Org B", "b@x.sa")
    login("a@x.sa").post("/call-intelligence/settings", json={"one_ring_hangup_enabled": True})
    login("b@x.sa").post("/call-intelligence/settings", json={"one_ring_hangup_enabled": False})
    add_line(a_id)
    add_campaign(a_id, add_contacts(a_id, 1))
    d = FakeDispatcher()
    at(OPEN)
    run_tick(OPEN, d)
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    assert ctx["call_intelligence"]["one_ring_hangup_enabled"] is True
    assert ctx["call_intelligence"]["instant_skip_enabled"] is True  # defaults kept for the rest


# ---------------- smart keys ----------------
def test_smart_keys_needs_sign_in_and_admin():
    assert TestClient(create_app()).get("/api/v1/keys/auto-detect").status_code == 401
    assert TestClient(create_app()).post("/api/v1/keys/auto-detect", json={}).status_code == 401
    org_id, _ = make_org("Org A", "a@x.sa")
    add_user(org_id, "viewer@x.sa", Role.viewer)
    viewer = login("viewer@x.sa")
    assert viewer.get("/api/v1/keys/auto-detect").status_code == 200
    assert viewer.post("/api/v1/keys/auto-detect", json={"text": "x"}).status_code == 403
    owner = login("a@x.sa")
    assert owner.post("/api/v1/keys/auto-detect", json={"text": "", "probe": False}).status_code == 200


# ---------------- Quick Launch readiness ----------------
def test_quick_launch_readiness_is_real_and_links_to_the_fix():
    org_id, _ = make_org("Org A", "a@x.sa")
    a = login("a@x.sa")
    res = a.get("/call-intelligence/onboarding/status").json()
    assert res["completed_count"] == 0 and res["ready"] is False
    assert [s["ready"] for s in res["steps"]] == [False, False, False]
    assert [s["href"] for s in res["steps"]] == ["/phones", "/agent-studio", "/leads"]

    add_line(org_id)
    add_contacts(org_id, 1)
    assert a.post("/agents", json={"name": "سارة"}).status_code == 201
    res = a.get("/call-intelligence/onboarding/status").json()
    assert [s["ready"] for s in res["steps"]] == [True, True, True]
    assert res["completed_count"] == 3


# ---------------- company's own brand ----------------
def test_addons_use_the_companys_own_name_and_website():
    from app import human_kb_tone
    from app.addon_brand import clear_cache, current_brand

    org_id, _ = make_org("Org A", "a@x.sa")
    a = login("a@x.sa")
    r = a.put("/workspace/profile", json={"name": "مطعم الورد", "website": "https://www.alward.sa/menu"})
    assert r.status_code == 200, r.text
    clear_cache()
    set_current_org(org_id)
    try:
        b = current_brand()
        assert b["name"] == "مطعم الورد" and b["domain"] == "alward.sa"
        assert "alward.sa" in human_kb_tone.polite_attribution_reply({}, lang="ar")
        prompt = human_kb_tone.build_kb_system_prompt(human_kb_tone.load_active_kb(None), lang="en")
        assert "مطعم الورد (alward.sa)" in prompt
    finally:
        set_current_org(None)
    # Outside a request: the brand config, never another business.
    assert current_brand()["name"]


@pytest.mark.parametrize("name", ["yaajes", "ياجس", "yajes"])
def test_no_hard_coded_business_in_addons(name):
    import pathlib

    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    hits = [p.name for p in app_dir.rglob("*.py") if name in p.read_text(encoding="utf-8").lower()]
    assert hits == []


def test_engine_outside_request_has_no_company():
    from app.addon_scope import NoCompany
    from app.routers.call_intelligence import _STORE

    with pytest.raises(NoCompany):
        _STORE.get_settings()
