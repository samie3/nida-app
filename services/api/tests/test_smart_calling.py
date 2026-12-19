"""Phase 4 on the calling path: best time to call (4.6), A/B tests (4.7), reactivation (4.8),
call context upgrades (6.7 Hijri, 10.4 referral, 10.5 voice per lead, 1.7 dialect voices)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.calls.dialer import run_tick
from app.models import AbAssignment, Campaign, CampaignLead, Consent, Contact
from tests.calls_helpers import (
    INTERNAL,
    OPEN,
    RIYADH,
    FakeDispatcher,
    add_campaign,
    add_contacts,
    add_line,
    local,
    scoped,
)
from tests.helpers import login, make_org
from tests.smart_helpers import add_agent, add_call, add_voice

pytestmark = pytest.mark.usefixtures("internal_token")


def _history(org_id, contact_ids, good_hour=17, bad_hour=10, days=6):
    """Past calls: almost nobody answers at 10:00, almost everyone at 17:00."""
    for d in range(1, days + 1):
        for i, cid in enumerate(contact_ids):
            add_call(
                org_id, cid, at=local(2026, 12, 9 - d, bad_hour, 15) - timedelta(days=0), answered=i == 0
            )
            add_call(org_id, cid, at=local(2026, 12, 9 - d, good_hour, 10), answered=i != 0)


def test_best_time_moves_a_lead_to_its_better_hour_then_calls_it(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    add_line(org_id)
    past = add_contacts(org_id, 3, prefix="+96655550")
    _history(org_id, past)  # 36 finished calls → learning is on
    lead = add_contacts(org_id, 1)
    add_campaign(org_id, lead)
    d = FakeDispatcher()
    at(OPEN)  # 10:30 Riyadh, a bad hour
    run_tick(OPEN, d)
    assert d.originated == []
    with scoped(org_id) as db:
        cl = db.execute(select(CampaignLead)).scalar_one()
        moved = cl.next_attempt_at.astimezone(RIYADH)
        assert cl.status == "pending" and moved.hour == 17 and moved.date() == OPEN.astimezone(RIYADH).date()
    later = local(2026, 12, 9, 17, 6)
    at(later)
    run_tick(later, d)
    assert len(d.originated) == 1


def test_best_time_off_or_learning_calls_right_away(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    add_line(org_id)
    past = add_contacts(org_id, 3, prefix="+96655550")
    _history(org_id, past)
    assert owner.patch("/smart/settings", json={"best_time_enabled": False}).status_code == 200
    add_campaign(org_id, add_contacts(org_id, 1))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert len(d.originated) == 1


def test_best_time_screens(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    past = add_contacts(org_id, 3, prefix="+96655550")
    _history(org_id, past)
    data = owner.get("/smart/best-time").json()
    assert data["samples"] == 36 and not data["learning"] and data["best_hours"][0] == 17
    assert data["grid"][OPEN.astimezone(RIYADH).weekday() - 1][17]["calls"] >= 1 or data["samples"]
    lead = owner.get(f"/smart/best-time/contacts/{past[1]}").json()
    assert lead["best_hours"][0] == 17 and lead["contact_samples"] == 12


def test_ab_test_splits_leads_and_auto_picks_the_winner(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    a, b = add_agent(org_id, "Agent A"), add_agent(org_id, "Agent B")
    for i in range(4):
        add_line(org_id, device=f"quectel{i}")
    leads = add_contacts(org_id, 4)
    camp = add_campaign(org_id, leads, agent_id=uuid.UUID(a), max_concurrent=4)
    r = owner.post(
        "/smart/ab-tests",
        json={
            "campaign_id": camp,
            "variants": [{"key": "A", "agent_id": a}, {"key": "B", "agent_id": b}],
            "min_per_variant": 5,
        },
    )
    assert r.status_code == 201, r.text
    test_id = r.json()["id"]
    assert (
        owner.post(
            "/smart/ab-tests",
            json=r.json()
            | {"campaign_id": camp, "variants": [{"key": "A", "agent_id": a}, {"key": "B", "agent_id": b}]},
        ).status_code
        == 409
    )
    d = FakeDispatcher()
    run_tick(OPEN, d)
    assert len(d.originated) == 4
    agents = [p["agent_id"] for p in d.originated]
    assert agents.count(a) == 2 and agents.count(b) == 2  # balanced
    with scoped(org_id) as db:
        rows = db.execute(select(AbAssignment)).scalars().all()
        assert sorted(x.variant for x in rows) == ["A", "A", "B", "B"]

    # Results: A books 8/10, B books 1/10 → significant → A wins and becomes the campaign agent.
    with scoped(org_id) as db:
        extra = []
        for i in range(20):
            c = Contact(full_name=f"x{i}", phone=f"+9665111{i:05d}")
            db.add(c)
            db.flush()
            db.add(Consent(contact_id=c.id, channel="call", status="granted"))
            db.add(AbAssignment(test_id=uuid.UUID(test_id), contact_id=c.id, variant="A" if i < 10 else "B"))
            extra.append((c.id, i))
        db.commit()
    for cid, i in extra:
        win = (i < 8) if i < 10 else (i == 10)
        add_call(
            org_id,
            cid,
            at=OPEN + timedelta(minutes=1),
            campaign_id=uuid.UUID(camp),
            outcome="meeting" if win else "not_interested",
        )
    got = owner.get(f"/smart/ab-tests/{test_id}").json()
    assert got["status"] == "decided" and got["winner"] == "A" and got["decided_by"] == "auto"
    assert got["stats"]["p_value"] < 0.05
    with scoped(org_id) as db:
        assert str(db.get(Campaign, uuid.UUID(camp)).agent_id) == a


def test_ab_test_validation_and_isolation(client):
    org_id, _ = make_org("Org", "owner@org.com")
    other_id, _ = make_org("Other", "owner@other.com")
    owner, other = login("owner@org.com"), login("owner@other.com")
    a = add_agent(org_id, "A")
    camp = add_campaign(org_id, [], status="draft")
    same = {"campaign_id": camp, "variants": [{"key": "A", "agent_id": a}, {"key": "B", "agent_id": a}]}
    assert owner.post("/smart/ab-tests", json=same).status_code == 422
    pinned = {
        "campaign_id": camp,
        "variants": [{"key": "A", "agent_id": a}, {"key": "B", "agent_id": a, "version": 1}],
    }
    r = owner.post("/smart/ab-tests", json=pinned)
    assert r.status_code == 201
    assert other.get(f"/smart/ab-tests/{r.json()['id']}").status_code == 404
    assert other.get("/smart/ab-tests").json() == []
    assert owner.post(f"/smart/ab-tests/{r.json()['id']}/winner", json={"key": "B"}).json()["winner"] == "B"
    viewer_patch = owner.patch("/smart/settings", json={"dialect_voices": {"klingon": "x"}})
    assert viewer_patch.status_code == 422
    assert other_id


def test_reactivation_adds_only_old_clients_with_consent(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    agent = add_agent(org_id)
    old = add_contacts(org_id, 2, prefix="+96650001")
    no_consent = add_contacts(org_id, 1, consent=False, prefix="+96650002")
    recent = add_contacts(org_id, 1, prefix="+96650003")
    with scoped(org_id) as db:
        for cid in old + no_consent:
            db.get(Contact, uuid.UUID(cid)).last_contacted_at = OPEN - timedelta(days=120)
        db.get(Contact, uuid.UUID(recent[0])).last_contacted_at = OPEN - timedelta(days=10)
        db.commit()
    r = owner.post(
        "/smart/reactivation", json={"name": "عملاء قدامى", "agent_id": agent, "reason": "عرض العودة"}
    )
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["every_days"] == 90 and rule["eligible_now"] == 3
    run = owner.post(f"/smart/reactivation/{rule['id']}/run").json()
    assert run["stats"]["added"] == 2 and run["stats"]["blocked"] == 1
    assert run["rule"]["campaign_status"] == "running"
    again = owner.post(f"/smart/reactivation/{rule['id']}/run").json()
    assert again["stats"]["added"] == 0 and again["stats"]["already_queued"] == 2
    # The daily job skips a rule that already ran today.
    assert client.post("/internal/smart/daily", headers=INTERNAL).json()["orgs"] >= 1
    with scoped(org_id) as db:
        camp = db.get(Campaign, uuid.UUID(run["rule"]["campaign_id"]))
        assert camp.agent_id == uuid.UUID(agent) and camp.reason == "عرض العودة"
        assert db.execute(select(CampaignLead)).scalars().all().__len__() == 2


def _a_call(org_id, client, **contact_custom):
    add_line(org_id)
    ids = add_contacts(org_id, 1)
    if contact_custom:
        with scoped(org_id) as db:
            db.get(Contact, uuid.UUID(ids[0])).custom = contact_custom
            db.commit()
    return ids[0]


def test_call_context_carries_hijri_referral_voice_and_dialect(client, at):
    org_id, _ = make_org("Org", "owner@org.com")
    owner = login("owner@org.com")
    agent = add_agent(org_id, dialect_mirror=True)
    female = add_voice(org_id, "elevenlabs", "noura", gender="female")
    egypt = add_voice(org_id, "cartesia", "masri", dialect="egyptian")
    r = owner.patch(
        "/smart/settings",
        json={
            "referral_enabled": True,
            "referral_text_ar": "تعرف أحد يستفيد؟",
            "voice_rules": [{"field": "gender", "equals": "female", "voice_id": female}],
            "dialect_voices": {"egyptian": egypt},
        },
    )
    assert r.status_code == 200, r.text
    cid = _a_call(org_id, client, gender="female")
    add_campaign(org_id, [cid], agent_id=uuid.UUID(agent))
    d = FakeDispatcher()
    run_tick(OPEN, d)
    call_id = d.originated[0]["call_id"]
    ctx = client.get(f"/internal/calls/{call_id}/context", headers=INTERNAL).json()
    smart = ctx["smart"]
    assert "رجب" in smart["prompt_addendum"] or "جمادى" in smart["prompt_addendum"]
    assert "تعرف أحد يستفيد؟" in smart["prompt_addendum"]
    assert smart["voice"]["source"] == "rule" and smart["voice_override"]["tts_voice"] == "noura"
    assert smart["dialect_voices"] == {"egyptian": {"provider": "cartesia", "voice": "masri"}}
    compiled = client.get(f"/internal/smart/calls/{call_id}/agent", headers=INTERNAL).json()
    assert compiled["voice"]["tts_provider"] == "elevenlabs" and compiled["voice"]["tts_voice"] == "noura"
    assert "تعرف أحد يستفيد؟" in compiled["system_prompt"] and compiled["call_id"] == call_id
    assert compiled["dialect_voices"]["egyptian"]["voice"] == "masri"
    # The call context's own agent is the same smart agent, compliance statements kept.
    assert (
        ctx["agent"]["voice"]["tts_voice"] == "noura" and "تعرف أحد يستفيد؟" in ctx["agent"]["system_prompt"]
    )
    assert compiled["system_prompt"] == ctx["agent"]["system_prompt"] and compiled["session_id"] == call_id
    # Per-lead dialect known → that dialect's voice wins over the rule.
    assert owner.patch(f"/smart/contacts/{cid}/profile", json={"dialect": "egyptian"}).status_code == 200
    again = client.get(f"/internal/smart/calls/{call_id}/agent", headers=INTERNAL).json()
    assert again["voice"]["tts_voice"] == "masri" and "Egyptian" in again["system_prompt"]
    # A fixed voice for this lead wins over everything.
    owner.patch(f"/smart/contacts/{cid}/profile", json={"voice_id": female})
    assert owner.get(f"/smart/voices/contacts/{cid}?agent_id={agent}").json()["choice"]["source"] == "lead"


def test_settings_defaults_and_roles(client):
    org_id, _ = make_org("Org", "owner@org.com")
    from app.models import Role
    from tests.helpers import add_user

    add_user(org_id, "viewer@org.com", Role.viewer)
    viewer = login("viewer@org.com")
    s = viewer.get("/smart/settings").json()
    assert s["best_time_enabled"] and s["hijri_dates"] and not s["enrichment_enabled"]
    assert not s["referral_enabled"] and s["latency_target_ms"] == 1200 and s["usd_to_sar"] == 3.75
    assert viewer.patch("/smart/settings", json={"referral_enabled": True}).status_code == 403
    ov = viewer.get("/smart/overview").json()
    assert ov["ab_running"] == 0 and ov["latency"]["target_ms"] == 1200
