"""Phase 3 messaging: inbox, sending rules (consent, opt-out, WhatsApp window, hours), opt-out keywords,
inbound SMS / WhatsApp webhooks (signature), email unsubscribe, tenancy."""

import hashlib
import hmac
import json
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.crypto import encrypt
from app.messaging.channels import FAKE_OUTBOX
from app.messaging.optout import is_opt_out
from app.messaging.service import unsubscribe_token
from app.models import ChannelSettings, Consent, Contact, DncEntry, Message, MessageTemplate, Role
from tests.calls_helpers import INTERNAL, LATE, OPEN, add_line, scoped
from tests.helpers import add_user, login, make_org


def _contact(org_id, phone="+966501112233", email="lead@example.com", consent_channel=None, name="سارة"):
    with scoped(org_id) as db:
        c = Contact(full_name=name, phone=phone, email=email)
        db.add(c)
        db.flush()
        if consent_channel:
            db.add(Consent(contact_id=c.id, channel=consent_channel, status="granted", proof="form"))
        db.commit()
        return str(c.id)


def _inbound_whatsapp(org_id, contact_phone="+966501112233", text="مرحبا", minutes_ago=5):
    from app import clock

    with scoped(org_id) as db:
        c = db.execute(select(Contact).where(Contact.phone == contact_phone)).scalar_one()
        db.add(
            Message(
                contact_id=c.id,
                channel="whatsapp",
                direction="in",
                status="received",
                body=text,
                created_at=clock.now() - timedelta(minutes=minutes_ago),
            )
        )
        db.commit()


def test_opt_out_keywords():
    for t in ["STOP", "stop", " Stop! ", "إيقاف", "ايقاف", "الغاء الاشتراك", "إلغاء الاشتراك", "unsubscribe",
              "please stop", "لا ترسلوا", "شيلوا رقمي"]:  # fmt: skip
        assert is_opt_out(t), t
    for t in [
        "cancel my appointment tomorrow please",
        "متى الموعد؟",
        "I want to stop by your office later today",
        "",
    ]:
        assert not is_opt_out(t), t


def test_send_sms_reply_and_inbox(at):
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    cid = _contact(org_id)
    c = login("o@clinic.sa")
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "أهلاً {{first_name}}"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "sent"
    assert FAKE_OUTBOX.last("sms").body == "أهلاً سارة"
    convs = c.get("/inbox/conversations").json()
    assert convs["total"] == 1 and convs["items"][0]["last"]["body"] == "أهلاً سارة"
    thread = c.get(f"/inbox/conversations/{cid}").json()
    assert [m["direction"] for m in thread["messages"]] == ["out"]
    # timeline event
    detail = c.get(f"/contacts/{cid}").json()
    assert any(e["kind"] == "message" for e in detail.get("events", detail.get("timeline", [])))


def test_assign_a_conversation_and_filter_by_assignee(at):
    org_id, _ = make_org("Clinic", "o@assign.sa")
    agent_id = add_user(org_id, "agent@assign.sa", Role.agent)
    make_org("Other", "o@other-assign.sa")
    cid = _contact(org_id)
    _inbound_whatsapp(org_id)
    owner, agent = login("o@assign.sa"), login("agent@assign.sa")
    assert owner.get("/inbox/conversations?assignee=none").json()["total"] == 1
    r = owner.post(f"/inbox/conversations/{cid}/assign", json={"user_id": str(agent_id)})
    assert r.status_code == 200 and r.json()["owner_user_id"] == str(agent_id)
    assert owner.get("/inbox/conversations?assignee=none").json()["total"] == 0
    assert owner.get("/inbox/conversations?assignee=me").json()["total"] == 0
    mine = agent.get("/inbox/conversations?assignee=me").json()
    assert mine["total"] == 1 and mine["items"][0]["owner_user_id"] == str(agent_id)
    assert agent.get(f"/inbox/conversations/{cid}").json()["contact"]["owner_user_id"] == str(agent_id)
    assert owner.get(f"/inbox/conversations?assignee={agent_id}").json()["total"] == 1
    # Someone from another company can't be assigned; nobody can be (unassign).
    with scoped(org_id) as db:
        from app.models import User

        other = db.execute(select(User.id).where(User.email == "o@other-assign.sa")).scalar_one_or_none()
    stranger = other or uuid.uuid4()
    assert (
        owner.post(f"/inbox/conversations/{cid}/assign", json={"user_id": str(stranger)}).status_code == 422
    )
    assert (
        owner.post(f"/inbox/conversations/{cid}/assign", json={"user_id": None}).json()["owner_user_id"]
        is None
    )
    assert owner.get("/inbox/conversations?assignee=bogus").status_code == 422


def test_promo_needs_consent_per_channel(at):
    org_id, _ = make_org("Shop", "o@shop.sa")
    cid = _contact(org_id)
    c = login("o@shop.sa")
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "عرض!", "purpose": "promo"}
    )
    assert r.json()["status"] == "blocked" and r.json()["error"] == "no_consent"
    with scoped(org_id) as db:
        db.add(Consent(contact_id=uuid.UUID(cid), channel="sms", status="granted", proof="x"))
        db.commit()
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "عرض!", "purpose": "promo"}
    )
    assert r.json()["status"] == "sent"
    # SMS consent does not cover email
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "email", "body": "Offer", "purpose": "promo"}
    )
    assert r.json()["error"] == "no_consent"


def test_whatsapp_24h_window_and_template(at):
    org_id, _ = make_org("Realty", "o@realty.sa")
    cid = _contact(org_id)
    c = login("o@realty.sa")
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "body": "hello"})
    assert r.json()["error"] == "whatsapp_window_closed"
    tpl = c.post(
        "/messaging/templates",
        json={"name": "follow", "channel": "whatsapp", "body": "مرحبا {{name}}", "wa_template_name": "follow_up",
              "wa_params": ["name"]},
    ).json()  # fmt: skip
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "template_id": tpl["id"]})
    assert r.json()["status"] == "sent", r.json()
    sent = FAKE_OUTBOX.last("whatsapp")
    assert sent.template == {"name": "follow_up", "language": "ar", "params": ["سارة"]}
    _inbound_whatsapp(org_id, minutes_ago=60)
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "body": "free text now ok"})
    assert r.json()["status"] == "sent"
    assert FAKE_OUTBOX.last("whatsapp").template is None
    assert c.get(f"/inbox/conversations/{cid}").json()["whatsapp_window_open"] is True


def test_landline_cannot_get_sms(at):
    org_id, _ = make_org("B2B", "o@b2b.sa")
    cid = _contact(org_id, phone="+966112345678")
    c = login("o@b2b.sa")
    assert (
        c.post(f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "x"}).json()["error"]
        == "no_address"
    )


def test_inbound_sms_creates_contact_and_opt_out_everywhere(client, internal_token, at):
    org_id, _ = make_org("Gym", "o@gym.sa")
    add_line(org_id, device="quectel0", box="office")
    r = client.post(
        "/internal/messages/sms/inbound",
        headers=INTERNAL,
        json={"box": "office", "device": "quectel0", "from": "0559998877", "text": "متى تفتحون؟"},
    )
    assert r.status_code == 200, r.text
    with scoped(org_id) as db:
        contact = db.execute(select(Contact).where(Contact.phone == "+966559998877")).scalar_one()
        assert contact.source == "inbound_sms"
    # base64 body (what the dialplan sends) + Arabic opt-out keyword
    import base64

    b64 = base64.b64encode("إيقاف".encode()).decode()
    r = client.post(
        "/internal/messages/sms/inbound",
        headers=INTERNAL,
        json={"box": "office", "device": "quectel0", "from": "+966559998877", "b64": b64},
    )
    assert r.status_code == 200
    with scoped(org_id) as db:
        contact = db.execute(select(Contact).where(Contact.phone == "+966559998877")).scalar_one()
        assert contact.opted_out_at is not None
        assert db.execute(select(DncEntry).where(DncEntry.phone == "+966559998877")).scalar_one()
        confirm = db.execute(
            select(Message).where(Message.direction == "out", Message.purpose == "optout_confirm")
        ).scalar_one()
        assert confirm.status == "sent"
    # now nothing else goes out on any channel
    c = login("o@gym.sa")
    for ch in ("sms", "whatsapp", "email"):
        r = c.post(f"/inbox/conversations/{contact.id}/send", json={"channel": ch, "body": "hi"})
        assert r.json()["status"] == "blocked", ch
    # the dialplan's form post works too
    r = client.post(
        "/internal/messages/sms/inbound/form",
        headers=INTERNAL,
        data={
            "box": "office",
            "device": "quectel0",
            "from": "0559998800",
            "b64": base64.b64encode(b"hi").decode(),
        },
    )
    assert r.status_code == 200 and r.json()["message_id"]
    # unknown line -> 404
    r = client.post(
        "/internal/messages/sms/inbound",
        headers=INTERNAL,
        json={"box": "x", "device": "y", "from": "0559998877"},
    )
    assert r.status_code == 404


def _wa_setup(org_id, secret="app-secret"):  # noqa: S107
    with scoped(org_id) as db:
        db.add(
            ChannelSettings(
                whatsapp_phone_number_id="1234567890",
                whatsapp_verify_token="verify-me",
                whatsapp_app_secret_enc=encrypt(secret),
            )
        )
        db.commit()


def _wa_payload(text="السلام عليكم", wa_id="966501112233", msg_id="wamid.1"):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "1234567890"},
                            "contacts": [{"wa_id": wa_id, "profile": {"name": "Ahmed"}}],
                            "messages": [
                                {"from": wa_id, "id": msg_id, "type": "text", "text": {"body": text}}
                            ],
                        }
                    }
                ]
            }
        ],
    }


def _sign(raw: bytes, secret="app-secret") -> str:  # noqa: S107
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_whatsapp_webhook_verify_signature_and_status(client, at):
    org_id, _ = make_org("Travel", "o@travel.sa")
    _wa_setup(org_id)
    url = f"/webhooks/whatsapp/{org_id}"
    ok = client.get(
        url, params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
    )
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get(url, params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
    assert bad.status_code == 403

    raw = json.dumps(_wa_payload()).encode()
    assert client.post(url, content=raw, headers={"Content-Type": "application/json"}).status_code == 401
    assert (
        client.post(url, content=raw, headers={"X-Hub-Signature-256": _sign(raw, "wrong")}).status_code == 401
    )
    r = client.post(url, content=raw, headers={"X-Hub-Signature-256": _sign(raw)})
    assert r.status_code == 200 and r.json()["received"] == 1
    # duplicate delivery is ignored
    r = client.post(url, content=raw, headers={"X-Hub-Signature-256": _sign(raw)})
    assert r.json()["received"] == 0
    with scoped(org_id) as db:
        contact = db.execute(select(Contact).where(Contact.phone == "+966501112233")).scalar_one()
        assert contact.full_name == "Ahmed"
    # reply inside the window, then a delivery receipt for it
    c = login("o@travel.sa")
    sent = c.post(
        f"/inbox/conversations/{contact.id}/send", json={"channel": "whatsapp", "body": "وعليكم السلام"}
    ).json()
    assert sent["status"] == "sent"
    with scoped(org_id) as db:
        ext = db.get(Message, uuid.UUID(sent["id"])).external_id
    status_payload = {
        "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1234567890"},
                                          "statuses": [{"id": ext, "status": "read"}]}}]}]
    }  # fmt: skip
    raw = json.dumps(status_payload).encode()
    assert client.post(url, content=raw, headers={"X-Hub-Signature-256": _sign(raw)}).json()["statuses"] == 1
    with scoped(org_id) as db:
        assert db.get(Message, uuid.UUID(sent["id"])).status == "read"
    # unread counter + mark read
    assert c.get("/inbox/conversations").json()["unread_total"] == 1
    assert c.post(f"/inbox/conversations/{contact.id}/read").status_code == 204
    assert c.get("/inbox/conversations?unread=true").json()["total"] == 0


def test_whatsapp_stop_reply_opts_out(client, at):
    org_id, _ = make_org("Edu", "o@edu.sa")
    _wa_setup(org_id)
    raw = json.dumps(_wa_payload(text="STOP", msg_id="wamid.stop")).encode()
    r = client.post(f"/webhooks/whatsapp/{org_id}", content=raw, headers={"X-Hub-Signature-256": _sign(raw)})
    assert r.status_code == 200
    with scoped(org_id) as db:
        c = db.execute(select(Contact).where(Contact.phone == "+966501112233")).scalar_one()
        assert c.opted_out_at is not None
    assert FAKE_OUTBOX.last("whatsapp").body.startswith("You have been unsubscribed")


def test_email_unsubscribe_one_click(client, at):
    org_id, _ = make_org("Store", "o@store.sa")
    cid = _contact(org_id)
    c = login("o@store.sa")
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "email", "body": "Hello", "subject": "Hi"}
    )
    assert r.json()["status"] == "sent"
    out = FAKE_OUTBOX.last("email")
    assert "/public/unsubscribe/" in out.unsubscribe_url and "/unsubscribe/" in out.unsubscribe_page
    token = out.unsubscribe_url.rsplit("/", 1)[1]
    assert client.get(f"/public/unsubscribe/{token}").json() == {"company": "Store", "unsubscribed": False}
    assert client.post(f"/public/unsubscribe/{token}").json()["unsubscribed"] is True
    assert client.post("/public/unsubscribe/not-a-token").status_code == 404
    with scoped(org_id) as db:
        assert db.get(Contact, uuid.UUID(cid)).opted_out_at is not None
        assert db.execute(select(DncEntry).where(DncEntry.phone == "+966501112233")).scalar_one()
    # the token belongs to one org + contact only
    assert unsubscribe_token(org_id, uuid.UUID(cid)) == token


def test_email_headers_one_click():
    from app.messaging.channels import OutMessage, build_email

    em = build_email(
        OutMessage(channel="email", to="a@b.sa", body="مرحبا", subject="S", from_name="Clinic",
                   unsubscribe_url="https://x/api/public/unsubscribe/T", unsubscribe_page="https://x/ar/unsubscribe/T"),
        "no-reply@clinic.sa",
    )  # fmt: skip
    assert em["List-Unsubscribe"] == "<https://x/api/public/unsubscribe/T>"
    assert em["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "https://x/ar/unsubscribe/T" in em.get_body(("plain",)).get_content()


def test_respect_hours_queues_then_outbox_sends(client, internal_token, at):
    from app.db import SessionLocal
    from app.messaging.service import SendRequest, send
    from app.models import Org
    from app.tenancy import scope_session

    org_id, _ = make_org("Late", "o@late.sa")
    cid = _contact(org_id)
    at(LATE)
    db = scope_session(SessionLocal(), org_id)
    org = db.get(Org, org_id)
    msg = send(
        db,
        org,
        SendRequest(channel="sms", contact=db.get(Contact, uuid.UUID(cid)), body="x", respect_hours=True),
    )
    assert msg.status == "queued" and msg.scheduled_at is not None
    db.commit()
    mid = msg.id
    db.close()
    assert client.post("/internal/messaging/tick", headers=INTERNAL).json().get("sent", 0) == 0
    at(OPEN + timedelta(days=1))
    assert client.post("/internal/messaging/tick", headers=INTERNAL).json()["sent"] == 1
    with scoped(org_id) as db:
        assert db.get(Message, mid).status == "sent"


def test_tenancy_and_roles(at):
    a_id, _ = make_org("A", "o@a.sa")
    b_id, _ = make_org("B", "o@b.sa")
    add_user(a_id, "viewer@a.sa", Role.viewer)
    cid = _contact(a_id)
    b = login("o@b.sa")
    assert b.get(f"/inbox/conversations/{cid}").status_code == 404
    assert b.post(f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "x"}).status_code == 404
    assert b.get("/inbox/conversations").json()["total"] == 0
    v = login("viewer@a.sa")
    assert v.get("/inbox/conversations").status_code == 200
    assert v.post(f"/inbox/conversations/{cid}/send", json={"channel": "sms", "body": "x"}).status_code == 403
    assert (
        v.post("/messaging/templates", json={"name": "t", "channel": "sms", "body": "b"}).status_code == 403
    )
    assert "whatsapp_verify_token" not in v.get("/messaging/settings").json()


def test_settings_and_channel_status(at):
    org_id, _ = make_org("Set", "o@set.sa")
    c = login("o@set.sa")
    r = c.put(
        "/messaging/settings",
        json={
            "whatsapp_phone_number_id": "1234",
            "whatsapp_app_secret": "s3cret",
            "daily_report_whatsapp": ["0501234567"],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["whatsapp_app_secret_set"] is True and "s3cret" not in json.dumps(body)
    assert body["daily_report_whatsapp"] == ["+966501234567"]
    assert body["whatsapp_webhook_url"].endswith(f"/webhooks/whatsapp/{org_id}")
    st = c.get("/messaging/channels").json()
    assert st["fake"] is True and st["sms"]["ready"] is True
    with scoped(org_id) as db:
        assert db.execute(select(MessageTemplate)).first() is None
