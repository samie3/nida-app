"""Phase 3 automations: triggers, conditions, delays, allowed hours / prayer pause, opt-out, actions."""

import uuid
from datetime import timedelta

from sqlalchemy import select

from app.calls.lifecycle import finish_call
from app.messaging.channels import FAKE_OUTBOX
from app.models import AutomationRun, Call, Callback, Contact, Notification, PipelineStage, Task
from tests.calls_helpers import ASR, INTERNAL, OPEN, add_contacts, scoped
from tests.helpers import login, make_org


def _auto(c, **kw):
    body = {
        "name": "Rule",
        "trigger": "no_answer",
        "actions": [{"type": "send_sms", "body": "حاولنا الاتصال بك يا {{first_name}}"}],
    }
    body.update(kw)
    r = c.post("/automations", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _tick(client):
    r = client.post("/internal/automations/tick", headers=INTERNAL)
    assert r.status_code == 200, r.text
    return r.json()


def _no_answer_call(org_id, contact_id):
    from app import clock

    with scoped(org_id) as db:
        call = Call(contact_id=uuid.UUID(contact_id), status="ringing", remote_number="+966500000000")
        db.add(call)
        db.flush()
        finish_call(db, call, status="no_answer", end_reason="no_answer", hangup_by=None, now=clock.now())
        db.commit()
        return call.id


def test_validation(at):
    make_org("V", "o@v.sa")
    c = login("o@v.sa")
    assert (
        c.post(
            "/automations",
            json={"name": "x", "trigger": "nope", "actions": [{"type": "send_sms", "body": "b"}]},
        ).status_code
        == 422
    )
    assert (
        c.post("/automations", json={"name": "x", "trigger": "no_answer", "actions": []}).status_code == 422
    )
    assert (
        c.post(
            "/automations", json={"name": "x", "trigger": "no_answer", "actions": [{"type": "send_sms"}]}
        ).json()["detail"]
        == "message_required"
    )
    bad_cond = {"name": "x", "trigger": "no_answer", "actions": [{"type": "send_sms", "body": "b"}],
                "conditions": [{"field": "contact.city", "op": "regex", "value": "x"}]}  # fmt: skip
    assert c.post("/automations", json=bad_cond).status_code == 422
    assert set(c.get("/automations/meta").json()["triggers"]) >= {"call_outcome", "no_answer", "callback_due"}


def test_no_answer_sms_then_task_with_delay(client, internal_token, at):
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    (cid,) = add_contacts(org_id, 1)
    c = login("o@clinic.sa")
    _auto(c, actions=[{"type": "send_sms", "body": "حاولنا الاتصال بك يا {{first_name}}"},
                      {"type": "create_task", "title": "اتصل يدويًا", "delay_minutes": 60}])  # fmt: skip
    _no_answer_call(org_id, cid)
    assert _tick(client)["steps"] == 1
    assert FAKE_OUTBOX.last("sms").body == "حاولنا الاتصال بك يا Lead"
    with scoped(org_id) as db:
        run = db.execute(select(AutomationRun)).scalar_one()
        assert run.status == "waiting" and run.step == 1
        assert db.execute(select(Task)).first() is None
    at(OPEN + timedelta(minutes=61))
    _tick(client)
    with scoped(org_id) as db:
        assert db.execute(select(AutomationRun)).scalar_one().status == "done"
        assert db.execute(select(Task)).scalar_one().title == "اتصل يدويًا"
    # same call again does not start a second run (dedupe per call)
    with scoped(org_id) as db:
        from app.automations.engine import emit

        call_id = db.execute(select(Call.id)).scalar_one()
        assert emit(db, None, "no_answer", uuid.UUID(cid), {}, dedupe=f"call:{call_id}") == 0


def test_prayer_pause_and_hours_wait(client, internal_token, at):
    org_id, _ = make_org("Pray", "o@pray.sa")
    (cid,) = add_contacts(org_id, 1)
    c = login("o@pray.sa")
    _auto(c)
    at(ASR)  # inside the Asr pause
    _no_answer_call(org_id, cid)
    _tick(client)
    assert FAKE_OUTBOX.last("sms") is None
    with scoped(org_id) as db:
        run = db.execute(select(AutomationRun)).scalar_one()
        assert run.status == "waiting" and run.next_run_at > ASR
        assert run.log[-1]["reason"] == "prayer"
        wake = run.next_run_at
    at(wake + timedelta(minutes=1))
    _tick(client)
    assert FAKE_OUTBOX.last("sms") is not None


def test_conditions_and_call_outcome(client, internal_token, at):
    org_id, _ = make_org("Cond", "o@cond.sa")
    a, b = add_contacts(org_id, 2)
    with scoped(org_id) as db:
        db.get(Contact, uuid.UUID(a)).city = "Jeddah"
        db.get(Contact, uuid.UUID(b)).city = "Riyadh"
        db.commit()
    c = login("o@cond.sa")
    auto = _auto(c, trigger="call_outcome", trigger_config={"outcomes": ["interested"]},
                 conditions=[{"field": "contact.city", "op": "eq", "value": "jeddah"}],
                 actions=[{"type": "notify_user", "title": "Hot lead"}])  # fmt: skip
    from app.automations.engine import emit
    from app.db import SessionLocal
    from app.tenancy import scope_session

    db = scope_session(SessionLocal(), org_id)
    assert emit(db, None, "call_outcome", uuid.UUID(a), {"outcome": "interested"}, dedupe="1") == 1
    assert emit(db, None, "call_outcome", uuid.UUID(a), {"outcome": "not_interested"}, dedupe="2") == 0
    assert emit(db, None, "call_outcome", uuid.UUID(b), {"outcome": "interested"}, dedupe="3") == 0
    db.commit()
    db.close()
    _tick(client)
    with scoped(org_id) as db:
        n = db.execute(select(Notification)).scalar_one()
        assert n.title == "Hot lead" and n.link == f"/leads/{a}"
    assert c.get("/notifications").json()["unread"] == 1
    assert c.post(
        f"/automations/{auto['id']}/test", json={"contact_id": a, "event": {"outcome": "interested"}}
    ).json()["matches"]
    runs = c.get(f"/automations/{auto['id']}/runs").json()
    assert runs[0]["status"] == "done" and runs[0]["log"][0]["result"] == "notified"


def test_opted_out_contact_gets_nothing_and_stage_tag_actions(client, internal_token, at):
    org_id, _ = make_org("Opt", "o@opt.sa")
    a, b = add_contacts(org_id, 2)
    with scoped(org_id) as db:
        db.get(Contact, uuid.UUID(a)).opted_out_at = OPEN
        stage = db.execute(select(PipelineStage).order_by(PipelineStage.position.desc())).scalars().first()
        db.commit()
        stage_id = str(stage.id)
    c = login("o@opt.sa")
    tag = c.post("/tags", json={"name": "vip"}).json()
    _auto(c, trigger="contact_created", actions=[
        {"type": "send_whatsapp_voice", "text": "hello"}, {"type": "schedule_call"},
        {"type": "move_stage", "stage_id": stage_id}, {"type": "add_tag", "tag_id": tag["id"]}])  # fmt: skip
    from app.automations.engine import emit
    from app.db import SessionLocal
    from app.tenancy import scope_session

    db = scope_session(SessionLocal(), org_id)
    emit(db, None, "contact_created", uuid.UUID(a), {"source": "import"}, dedupe="a")
    db.commit()
    db.close()
    _tick(client)
    with scoped(org_id) as db:
        run = db.execute(select(AutomationRun)).scalar_one()
        results = [x["result"] for x in run.log]
        # no TTS key -> voice note skipped; opted out -> no call; CRM actions still run
        assert results[0] == "skipped" and results[1] == "skipped"
        assert results[2:] == ["moved", "tagged"]
        assert db.execute(select(Callback)).first() is None
        assert str(db.get(Contact, uuid.UUID(a)).stage_id) == stage_id
    _ = b


def test_manual_contact_and_tag_triggers(client, internal_token, at):
    make_org("Trig", "o@trig.sa")
    c = login("o@trig.sa")
    tag = c.post("/tags", json={"name": "hot"}).json()
    _auto(c, name="welcome", trigger="contact_created", actions=[{"type": "send_sms", "body": "مرحبا"}])
    _auto(
        c,
        name="hot",
        trigger="tag_added",
        trigger_config={"tag_id": tag["id"]},
        actions=[{"type": "schedule_call"}],
    )
    r = c.post("/contacts", json={"full_name": "N", "phone": "0551234567"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert c.put(f"/contacts/{cid}/tags/{tag['id']}").status_code == 204
    _tick(client)
    assert FAKE_OUTBOX.last("sms").to == "+966551234567"
    org_id = c.get("/auth/me").json()["org"]["id"]
    with scoped(uuid.UUID(org_id)) as db:
        assert db.execute(select(Callback)).scalar_one().contact_id == uuid.UUID(cid)


def test_callback_due_trigger(client, internal_token, at):
    org_id, _ = make_org("Cb", "o@cb.sa")
    (cid,) = add_contacts(org_id, 1)
    with scoped(org_id) as db:
        db.add(Callback(contact_id=uuid.UUID(cid), due_at=OPEN + timedelta(minutes=10)))
        db.commit()
    c = login("o@cb.sa")
    _auto(
        c,
        trigger="callback_due",
        trigger_config={"minutes_before": 15},
        actions=[{"type": "send_sms", "body": "سنتصل بك بعد قليل"}],
    )
    _tick(client)
    _tick(client)  # second tick: no duplicate
    sms = [m for m in FAKE_OUTBOX.items if m.channel == "sms"]
    assert len(sms) == 1


def test_notification_read_is_per_user(client):
    """A company-wide notice read by one teammate stays unread for the others; private ones stay private."""
    from app.models import Role, User
    from tests.helpers import add_user

    org_id, _ = make_org("Bell", "o@bell.sa")
    add_user(org_id, "a@bell.sa", Role.agent)
    with scoped(org_id) as db:
        agent = db.execute(select(User).where(User.email == "a@bell.sa")).scalar_one()
        db.add(Notification(title="Everyone"))
        db.add(Notification(title="Only the agent", user_id=agent.id))
        db.commit()
    owner, agent_c = login("o@bell.sa"), login("a@bell.sa")
    assert owner.get("/notifications").json()["unread"] == 1
    assert agent_c.get("/notifications").json()["unread"] == 2
    assert agent_c.post("/notifications/read").status_code == 204
    assert agent_c.get("/notifications").json()["unread"] == 0
    assert all(n["read"] for n in agent_c.get("/notifications").json()["items"])
    owner_view = owner.get("/notifications").json()
    assert owner_view["unread"] == 1 and owner_view["items"][0]["read"] is False
    assert owner.post("/notifications/read").status_code == 204
    assert owner.post("/notifications/read").status_code == 204  # twice is harmless
    assert owner.get("/notifications").json()["unread"] == 0
