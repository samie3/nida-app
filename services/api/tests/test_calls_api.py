"""Phase 2 HTTP API: lines, campaigns, call rules, internal endpoints, and tenant isolation on every new table."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.calls.dialer import run_tick
from app.models import Call, Callback, Contact, Role, SimLine, TeamMember
from tests.calls_helpers import (
    INTERNAL,
    OPEN,
    FakeDispatcher,
    add_campaign,
    add_contacts,
    add_line,
    scoped,
)
from tests.helpers import add_user, login, make_org

pytestmark = pytest.mark.usefixtures("internal_token")


def test_internal_endpoints_need_the_token(client):
    assert client.post("/internal/dialer/tick").status_code == 401
    assert client.post("/internal/dialer/tick", headers={"X-Internal-Token": "wrong"}).status_code == 401
    assert client.post("/internal/dialer/tick", headers=INTERNAL).status_code == 200


def test_lines_crud_health_and_roles(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_user(org_id, "agent@org.com", Role.agent)
    owner = login("owner@org.com")
    r = owner.post("/lines", json={"name": "STC 1", "device": "quectel0", "daily_cap": 30})
    assert r.status_code == 201, r.text
    line = r.json()
    assert line["health"] == "unknown" and line["calls_today"] == 0
    assert owner.post("/lines", json={"name": "dup", "device": "quectel0"}).status_code == 409
    assert owner.post("/lines", json={"name": "bad", "device": "../etc"}).status_code == 422
    # The SIM Box reports in: line turns green.
    hb = client.post(
        "/internal/lines/heartbeat",
        json={
            "devices": [
                {"device": "quectel0", "status": "online", "signal": 80, "volte": True},
                {"device": "x9"},
            ]
        },
        headers=INTERNAL,
    ).json()
    assert hb == {"updated": 1, "unknown": ["x9"]}
    at(OPEN.replace(year=2100))  # far future: heartbeat counts as stale
    rows = owner.get("/lines").json()
    assert rows[0]["signal"] == 80 and rows[0]["volte"] is True
    agent = login("agent@org.com")
    assert agent.get("/lines").status_code == 200
    assert agent.patch(f"/lines/{line['id']}", json={"daily_cap": 5}).status_code == 403
    assert owner.patch(f"/lines/{line['id']}", json={"daily_cap": 5}).json()["daily_cap"] == 5


def test_campaign_preview_create_start_pause(at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    tag = owner.post("/tags", json={"name": "riyadh"}).json()
    consented = add_contacts(org_id, 3)
    not_consented = add_contacts(org_id, 2, consent=False, prefix="+96650007")
    for cid in consented + not_consented:
        owner.put(f"/contacts/{cid}/tags/{tag['id']}")
    owner.post("/dnc", json={"phone": "+966500000000"})
    prev = owner.post("/campaigns/preview", json={"tag_ids": [tag["id"]], "purpose": "promo"}).json()
    assert prev == {"total": 5, "eligible": 2, "no_consent": 2, "dnc": 1, "no_phone": 0}
    body = {"name": "Winter offer", "tag_ids": [tag["id"]], "reason": "عرض الشتاء", "window_start": "10:00"}
    camp = owner.post("/campaigns", json=body).json()
    assert camp["status"] == "draft" and camp["stats"]["pending"] == 2 and camp["stats"]["blocked"] == 3
    assert camp["stats"]["blocked_reasons"] == {"no_consent": 2, "dnc": 1}
    assert owner.post(f"/campaigns/{camp['id']}/start").json()["detail"] == "no_lines"
    add_line(org_id)
    started = owner.post(f"/campaigns/{camp['id']}/start").json()
    assert started["status"] == "running"
    assert owner.delete(f"/campaigns/{camp['id']}").status_code == 409
    leads = owner.get(f"/campaigns/{camp['id']}/leads?status=blocked").json()
    assert leads["total"] == 3
    # Consent arrives later -> re-check unblocks the lead.
    owner.post(f"/contacts/{not_consented[0]}/consents", json={"channel": "call", "proof": "signed form"})
    assert owner.post(f"/campaigns/{camp['id']}/leads", json={}).json() == {
        "added": 0,
        "unblocked": 1,
        "blocked": 0,
    }
    assert owner.post(f"/campaigns/{camp['id']}/pause").json()["status"] == "paused"
    bad = owner.post("/campaigns", json={"name": "x", "window_start": "20:00", "window_end": "10:00"})
    assert bad.status_code == 422


def test_call_rules_validation_and_warnings(at):
    make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    rules = owner.get("/compliance/rules").json()
    assert (rules["allowed_start"], rules["allowed_end"], rules["prayer_city"]) == (
        "09:00",
        "22:00",
        "jeddah",
    )
    assert rules["warnings"] == []
    r = owner.patch("/compliance/rules", json={"allowed_start": "08:00", "prayer_city": "riyadh"}).json()
    assert r["warnings"] == ["starts_before_recommended"] and round(r["latitude"], 1) == 24.7
    assert owner.patch("/compliance/rules", json={"allowed_start": "23:00"}).status_code == 422
    assert owner.patch("/compliance/rules", json={"prayer_city": "paris"}).status_code == 422
    # Recordings: one mixed track unless the company asks for stereo (customer left, AI right).
    assert rules["recording_stereo"] is False
    assert (
        owner.patch("/compliance/rules", json={"recording_stereo": True}).json()["recording_stereo"] is True
    )
    today = owner.get("/compliance/today").json()
    assert set(today["prayers"]) == {"fajr", "dhuhr", "asr", "maghrib", "isha"}
    assert today["can_call_now"] is True  # frozen at 10:30


def test_inbound_call_creates_lead_and_routes_to_line_agent(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, inbound_agent_id=None)
    r = client.post(
        "/internal/calls/inbound", json={"device": "quectel0", "from_number": "0551234567"}, headers=INTERNAL
    )
    body = r.json()
    assert body["action"] == "answer" and body["context"]["direction"] == "in"
    assert body["context"]["wait_for_greeting"] is False
    with scoped(org_id) as db:
        contact = db.execute(select(Contact)).scalar_one()
        assert (contact.phone, contact.source) == ("+966551234567", "inbound_call")
    unknown = client.post("/internal/calls/inbound", json={"device": "nope"}, headers=INTERNAL).json()
    assert unknown == {"action": "reject", "reason": "unknown_line"}


def test_transfer_to_team_and_self_hangup_reporting(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 1))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    call_id = d.originated[0]["call_id"]
    none = client.post(f"/internal/calls/{call_id}/transfer", json={}, headers=INTERNAL).json()
    assert none == {"ok": False, "reason": "no_one_available"}
    with scoped(org_id) as db:
        db.add(TeamMember(name="Sara", phone="0501112222", accepts_transfers=True))
        db.commit()
    t = client.post(f"/internal/calls/{call_id}/transfer", json={}, headers=INTERNAL).json()
    assert t == {"ok": True, "name": "Sara", "number": "+966501112222"}
    client.post(
        f"/internal/calls/{call_id}/events",
        json={"status": "completed", "hangup_by": "ai", "end_reason": "transferred"},
        headers=INTERNAL,
    )
    with scoped(org_id) as db:
        call = db.get(Call, call_id)
        assert (call.hangup_by, call.end_reason, call.transferred_to) == (
            "ai",
            "transferred",
            "Sara +966501112222",
        )


def test_live_board_and_history(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 2))
    run_tick(OPEN, FakeDispatcher())
    owner = login("owner@org.com")
    live = owner.get("/calls/live").json()
    assert len(live["calls"]) == 1 and live["today"]["calls"] == 1 and live["running_campaigns"] == 1
    assert live["status"]["can_call_now"] is True
    assert owner.get("/calls").json()["total"] == 1
    assert owner.get("/dashboard/summary").json()["calls_today"] == 1


def test_tenant_isolation_on_phase2_tables(client, at):
    a_org, _ = make_org("Org A", "owner@a.com")
    b_org, _ = make_org("Org B", "owner@b.com")
    b_line = add_line(b_org, box="b-box")
    b_camp = add_campaign(b_org, add_contacts(b_org, 1, prefix="+96650008"))
    run_tick(OPEN, FakeDispatcher())
    with scoped(b_org) as db:
        b_call = str(db.execute(select(Call.id)).scalar_one())
        contact_id = db.execute(select(Contact.id)).scalar_one()
        db.add(Callback(contact_id=contact_id, due_at=OPEN + timedelta(days=1)))
        db.commit()
        b_cb = str(db.execute(select(Callback.id)).scalar_one())
    a = login("owner@a.com")
    assert a.get("/lines").json() == []
    assert a.get("/campaigns").json() == []
    assert a.get("/calls").json()["total"] == 0
    assert a.get("/calls/live").json()["calls"] == []
    assert a.get("/callbacks").json() == []
    for path in (
        f"/campaigns/{b_camp}",
        f"/calls/{b_call}",
        f"/calls/{b_call}/recording",
        f"/campaigns/{b_camp}/leads",
    ):
        assert a.get(path).status_code == 404, path
    assert a.patch(f"/lines/{b_line}", json={"daily_cap": 1}).status_code == 404
    assert a.delete(f"/lines/{b_line}").status_code == 404
    assert a.post(f"/campaigns/{b_camp}/start").status_code == 404
    assert a.post(f"/calls/{b_call}/hangup").status_code == 404
    assert a.delete(f"/callbacks/{b_cb}").status_code == 404
    assert a.post("/campaigns", json={"name": "x", "line_ids": [b_line]}).status_code == 422
    assert a.post("/calls/test", json={"line_id": b_line, "to": "0551234567"}).status_code == 404
    # Org A's Stop All does not touch org B.
    assert a.post("/calls/stop-all").json()["calls_ended"] == 0
    with scoped(b_org) as db:
        assert db.execute(select(Call.status)).scalar_one() == "queued"
        assert db.execute(select(SimLine.daily_cap)).scalar_one() == 40


def test_campaign_agent_must_belong_to_the_company_and_is_cleared_on_delete():
    make_org("A", "owner@ag-a.com")
    make_org("B", "owner@ag-b.com")
    a, b = login("owner@ag-a.com"), login("owner@ag-b.com")
    mine = a.post("/agents", json={"name": "Sara"}).json()["id"]
    theirs = b.post("/agents", json={"name": "Noura"}).json()["id"]
    bad = a.post("/campaigns", json={"name": "X", "agent_id": theirs, "all_contacts": True})
    assert bad.status_code == 422 and bad.json()["detail"] == "invalid_reference"
    camp = a.post("/campaigns", json={"name": "X", "agent_id": mine, "all_contacts": True}).json()
    assert camp["agent_id"] == mine
    assert a.patch(f"/campaigns/{camp['id']}", json={"agent_id": theirs}).status_code == 422
    assert a.delete(f"/agents/{mine}").status_code == 204
    assert a.get(f"/campaigns/{camp['id']}").json()["agent_id"] is None


def test_owner_test_call_does_not_announce_a_made_up_reason(client, at):
    """The hardware test call has no campaign: the agent must not say 'I'm calling about test'."""
    from app.calls.dispatch import set_dispatcher

    at(OPEN)
    org_id, _ = make_org("Org", "owner@tc.com")
    line = add_line(org_id)
    owner = login("owner@tc.com")
    d = FakeDispatcher()
    set_dispatcher(d)
    try:
        r = owner.post("/calls/test", json={"line_id": str(line), "to": "0551234567"})
    finally:
        set_dispatcher(None)
    assert r.status_code == 201, r.text
    with scoped(org_id) as db:
        call = db.execute(select(Call)).scalar_one()
        assert call.flags["call_reason"] == ""
