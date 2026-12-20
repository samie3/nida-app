"""Campaign dialer: pacing, caps, retries, compliance gates, callbacks first, Stop All."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.calls.dialer import run_tick
from app.db import SessionLocal
from app.models import Call, Callback, Campaign, CampaignLead, ComplianceSettings, DncEntry
from tests.calls_helpers import (
    ASR,
    INTERNAL,
    LATE,
    OPEN,
    FakeDispatcher,
    add_campaign,
    add_contacts,
    add_line,
    local,
    scoped,
)
from tests.helpers import login, make_org

pytestmark = pytest.mark.usefixtures("internal_token")


def _calls(org_id, **where):
    with scoped(org_id) as db:
        q = select(Call)
        for k, v in where.items():
            q = q.where(getattr(Call, k) == v)
        return list(db.execute(q).scalars())


def _end(client, call_id, status="no_answer"):
    r = client.post(f"/internal/calls/{call_id}/events", json={"status": status}, headers=INTERNAL)
    assert r.status_code == 200, r.text


def test_twenty_lead_daily_campaign_runs_itself(client, at):
    """ROADMAP 2.3 'done when': a 20-lead campaign runs through one line, one call at a time."""
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, rest=0)
    camp = add_campaign(org_id, add_contacts(org_id, 20), daily_limit=20)
    d = FakeDispatcher()
    now = OPEN
    for _ in range(25):
        at(now)
        run_tick(now, d)
        for call in _calls(org_id, status="queued"):
            client.post(f"/internal/calls/{call.id}/events", json={"status": "in_progress"}, headers=INTERNAL)
            _end(client, call.id, "completed")
        now += timedelta(minutes=3)
    assert len(d.originated) == 20
    with scoped(org_id) as db:
        assert db.execute(select(func.count()).where(CampaignLead.status == "done")).scalar_one() == 20
        run_tick(now, d)
        assert db.get(Campaign, camp).status == "completed"


def test_pacing_one_call_per_line_and_max_concurrent(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, "quectel0")
    add_line(org_id, "quectel1")
    add_line(org_id, "quectel2")
    add_campaign(org_id, add_contacts(org_id, 10), max_concurrent=2)
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert len(d.originated) == 2  # three free lines, but the campaign allows two at once
    run_tick(OPEN, d)
    assert len(d.originated) == 2  # lines/campaign still busy: nothing new
    assert len({p["line"]["device"] for p in d.originated}) == 2


def test_daily_cap_per_sim_and_rest_between_calls(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, daily_cap=2, rest=120)
    add_campaign(org_id, add_contacts(org_id, 5))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert len(d.originated) == 1
    at(OPEN)
    _end(client, d.originated[0]["call_id"])
    run_tick(OPEN + timedelta(seconds=60), d)
    assert len(d.originated) == 1  # SIM resting
    run_tick(OPEN + timedelta(seconds=200), d)
    assert len(d.originated) == 2
    at(OPEN + timedelta(seconds=200))
    _end(client, d.originated[1]["call_id"])
    run_tick(OPEN + timedelta(minutes=30), d)
    assert len(d.originated) == 2  # daily cap of 2 reached


def test_offline_or_disabled_lines_are_not_used(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, "quectel0", status="offline")
    add_line(org_id, "quectel1", enabled=False)
    add_campaign(org_id, add_contacts(org_id, 3))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert d.originated == []


def test_no_calls_outside_hours_or_during_prayer(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 3))
    d = FakeDispatcher()
    for t in (LATE, ASR, local(2026, 12, 11, 12, 30)):  # night, Asr, Friday Jumu'ah
        res = run_tick(t, d)
        assert d.originated == []
        assert res[0].gate in ("outside_hours", "prayer")


def test_promo_without_consent_is_blocked_service_is_not(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id, "quectel0")
    add_line(org_id, "quectel1")
    promo = add_campaign(org_id, add_contacts(org_id, 2, consent=False, prefix="+96650001"))
    add_campaign(org_id, add_contacts(org_id, 1, consent=False, prefix="+96650002"), purpose="service")
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert [p["to"] for p in d.originated] == ["+966500020000"]
    with scoped(org_id) as db:
        reasons = db.execute(
            select(CampaignLead.block_reason).where(CampaignLead.campaign_id == promo)
        ).scalars()
        assert set(reasons) == {"no_consent"}


def test_dnc_is_honored_immediately_even_for_an_already_queued_call(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    ids = add_contacts(org_id, 2)
    add_campaign(org_id, ids)
    d = FakeDispatcher()
    run_tick(OPEN, d)
    call_id = d.originated[0]["call_id"]
    # Customer is added to Do-Not-Call by the team a second later...
    owner = login("owner@org.com")
    assert owner.post("/dnc", json={"phone": d.originated[0]["to"]}).status_code == 201
    # ...the voice-worker's final check right before dialing refuses the call.
    r = client.get(f"/internal/calls/{call_id}/context", headers=INTERNAL)
    assert r.json() == {"allowed": False, "reason": "dnc"}
    assert _calls(org_id, id=call_id)[0].status == "failed"
    with scoped(org_id) as db:
        lead = db.execute(select(CampaignLead).where(CampaignLead.contact_id == ids[0])).scalar_one()
        assert lead.status == "blocked"


def test_no_answer_is_retried_after_delay_up_to_max_attempts(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 1), max_attempts=2, retry_minutes=60)
    d = FakeDispatcher()
    now = OPEN
    run_tick(now, d)
    _end(client, d.originated[-1]["call_id"], "no_answer")
    run_tick(now + timedelta(minutes=30), d)
    assert len(d.originated) == 1  # too early to retry
    run_tick(now + timedelta(minutes=61), d)
    assert len(d.originated) == 2
    _end(client, d.originated[-1]["call_id"], "busy")
    run_tick(now + timedelta(minutes=200), d)
    assert len(d.originated) == 2
    with scoped(org_id) as db:
        lead = db.execute(select(CampaignLead)).scalar_one()
        assert (lead.status, lead.attempts) == ("failed", 2)


def test_due_callback_goes_first_and_skips_promo_consent(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 3))
    [cb_contact] = add_contacts(org_id, 1, consent=False, prefix="+96650009")
    with scoped(org_id) as db:
        db.add(Callback(contact_id=cb_contact, due_at=OPEN - timedelta(minutes=1), requested_text="بعد ساعة"))
        db.add(Callback(contact_id=cb_contact, due_at=OPEN + timedelta(hours=3), requested_text="later"))
        db.commit()
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert d.originated[0]["to"] == "+966500090000"


def test_dispatch_failure_frees_the_lead(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 1))
    res = run_tick(OPEN, FakeDispatcher(fail=True))
    assert res[0].failed == 1
    with scoped(org_id) as db:
        lead = db.execute(select(CampaignLead)).scalar_one()
        assert lead.status == "pending" and lead.next_attempt_at is not None


def test_stuck_dialing_call_is_swept(at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 2))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    # created_at is the real DB time; move "now" far ahead so the call counts as stuck.
    with SessionLocal() as raw:
        created = raw.execute(select(Call.created_at)).scalar_one()
    run_tick(created + timedelta(minutes=10) if created > OPEN else OPEN + timedelta(minutes=10), d)
    assert _calls(org_id, end_reason="timeout")


def test_stop_all_pauses_campaigns_ends_calls_and_blocks_the_dialer(client, dispatcher, at):
    org_id, _ = make_org("Org", "owner@org.com")
    other_org, _ = make_org("Other", "owner@other.com")
    for org in (org_id, other_org):
        add_line(org, box="main" if org == org_id else "box-b")
        add_campaign(org, add_contacts(org, 3, prefix="+96650003" if org == org_id else "+96650004"))
    run_tick(OPEN, dispatcher)
    assert len(dispatcher.originated) == 2
    mine = next(p["call_id"] for p in dispatcher.originated if p["org_id"] == str(org_id))

    owner = login("owner@org.com")
    r = owner.post("/calls/stop-all")
    assert r.status_code == 200, r.text
    assert r.json() == {"paused": True, "campaigns_paused": 1, "calls_ended": 1}
    assert dispatcher.hung_up == [mine] and dispatcher.stopped == [str(org_id)]
    theirs = next(p["call_id"] for p in dispatcher.originated if p["org_id"] == str(other_org))
    _end(client, theirs, "completed")
    run_tick(OPEN + timedelta(minutes=5), dispatcher)
    assert len(dispatcher.originated) == 3  # only the other company kept calling
    assert owner.get("/calls-status").json()["reason"] == "stopped"
    with scoped(org_id) as db:
        assert db.execute(select(Campaign.status)).scalar_one() == "paused"
        assert db.execute(select(ComplianceSettings.calls_paused)).scalar_one() is True
    # Inbound calls are not answered by the AI while stopped.
    r = client.post(
        "/internal/calls/inbound", json={"device": "quectel0", "from_number": "0551112222"}, headers=INTERNAL
    )
    assert r.json() == {"action": "reject", "reason": "stopped"}
    # Resume needs admin; campaigns stay paused until started again on purpose.
    assert owner.post("/calls/resume").json() == {"paused": False}
    run_tick(OPEN + timedelta(minutes=10), dispatcher)
    assert len([p for p in dispatcher.originated if p["org_id"] == str(org_id)]) == 1


def test_dnc_entry_cancels_pending_callbacks(at):
    org_id, _ = make_org("Org", "owner@org.com")
    [cid] = add_contacts(org_id, 1)
    with scoped(org_id) as db:
        db.add(Callback(contact_id=cid, due_at=OPEN))
        db.commit()
    owner = login("owner@org.com")
    owner.post("/dnc", json={"phone": "+966500000000"})
    with scoped(org_id) as db:
        assert db.execute(select(Callback.status)).scalar_one() == "canceled"
        assert db.execute(select(func.count()).select_from(DncEntry)).scalar_one() == 1


def test_call_context_carries_the_compiled_agent_with_compliance_lines(client, at):
    """The phone agent gets its compiled prompt + a greeting with disclosure, who/why and recording notice."""
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    owner = login("owner@org.com")
    r = owner.post(
        "/agents",
        json={
            "name": "سارة",
            "greeting": "السلام عليكم {contact_name}",
            "disclosure_line": "",
            "recording_line": "",
        },
    )
    assert r.status_code == 201, r.text
    agent_id = r.json()["id"]
    import uuid as _uuid

    add_campaign(org_id, add_contacts(org_id, 2), agent_id=_uuid.UUID(agent_id), reason="عرض الصيف")
    d = FakeDispatcher()
    at(OPEN)
    run_tick(OPEN, d)
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    agent = ctx["agent"]
    assert agent["agent_id"] == agent_id and agent["agent_name"] == "سارة"
    g = agent["greeting"]
    assert g.startswith("السلام عليكم Lead")
    assert ctx["statements"]["ar"]["ai_disclosure"] in g  # standard line when the agent has none
    assert "عرض الصيف" in g  # outbound: company and reason (CST)
    assert ctx["statements"]["ar"]["recording_notice"] in g
    assert "This call:" in agent["system_prompt"] and "we called the customer" in agent["system_prompt"]
    assert agent["behaviour"]["ai_disclosure"] is True
    assert ctx["wait_for_greeting"] is True and agent["end_token"]
    assert ctx["flags"]["recording_stereo"] is False  # one mixed track by default
    with scoped(org_id) as db:
        db.execute(ComplianceSettings.__table__.update().values(recording_stereo=True))
        db.commit()
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    assert ctx["flags"]["recording_stereo"] is True

    # recording switched off for the company: the AI must not say the call is recorded
    with scoped(org_id) as db:
        db.execute(ComplianceSettings.__table__.update().values(recording_enabled=False))
        db.commit()
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    assert ctx["statements"]["ar"]["recording_notice"] not in ctx["agent"]["greeting"]
    assert ctx["agent"]["behaviour"]["recording_notice"] is False


def test_call_context_without_any_agent_has_none(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    add_campaign(org_id, add_contacts(org_id, 1))
    d = FakeDispatcher()
    at(OPEN)
    run_tick(OPEN, d)
    ctx = client.get(f"/internal/calls/{d.originated[0]['call_id']}/context", headers=INTERNAL).json()
    assert ctx["allowed"] is True and ctx["agent"] is None
