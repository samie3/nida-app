"""WhatsApp linked by QR: API <-> wa-bridge (mocked with httpx.MockTransport, no real WhatsApp)."""

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.crypto import encrypt
from app.messaging import wa_bridge
from app.messaging.channels import FAKE_OUTBOX
from app.models import ApiKey, ChannelSettings, Message, Role
from tests.calls_helpers import INTERNAL, scoped
from tests.helpers import add_user, login, make_org
from tests.test_phase3_messaging import _contact

QR = "data:image/png;base64,iVBORw0KGgo="


class Bridge:
    """A pretend wa-bridge: remembers sessions per company and every request it got."""

    def __init__(self):
        self.sessions: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict]] = []
        self.down = False
        self.send_fails = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        assert request.headers["x-internal-token"] == INTERNAL["X-Internal-Token"]
        body = json.loads(request.content) if request.content else {}
        parts = request.url.path.strip("/").split("/")
        self.calls.append((request.method, request.url.path, body))
        company = parts[1]
        s = self.sessions.setdefault(company, {"status": "disconnected"})
        if request.method == "POST" and parts[-1] == "start":
            if s["status"] != "connected":
                s.update(status="qr", qr=QR)
            return httpx.Response(200, json=s)
        if request.method == "GET":
            return httpx.Response(200, json=s)
        if request.method == "DELETE":
            self.sessions[company] = {"status": "disconnected"}
            return httpx.Response(200, json={"ok": True})
        if parts[-1] == "send":
            if s["status"] != "connected":
                return httpx.Response(409, json={"error": "not_linked"})
            if self.send_fails:
                return httpx.Response(502, json={"error": "send_failed"})
            return httpx.Response(200, json={"id": "3EB0ABC"})
        return httpx.Response(404)

    def link(self, company, phone="966501234567"):
        self.sessions[str(company)] = {"status": "connected", "phone": phone, "name": "Clinic"}


@pytest.fixture
def bridge(monkeypatch, internal_token):
    b = Bridge()
    monkeypatch.setattr(get_settings(), "wa_bridge_url", "http://wa-bridge:8090")
    monkeypatch.setattr(wa_bridge, "transport", httpx.MockTransport(b))
    return b


def test_off_when_no_bridge_configured():
    make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    assert c.get("/messaging/whatsapp-qr").json()["available"] is False
    assert c.post("/messaging/whatsapp-qr/start").json()["detail"] == "wa_bridge_off"


def test_link_flow_qr_then_connected_then_unlink(bridge):
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    r = c.post("/messaging/whatsapp-qr/start").json()
    assert r["available"] and r["status"] == "qr" and r["qr"] == QR
    assert c.get("/messaging/whatsapp-qr").json()["status"] == "qr"
    bridge.link(org_id)
    r = c.get("/messaging/whatsapp-qr").json()
    assert r["status"] == "connected" and r["phone"] == "+966501234567" and r["qr"] is None
    assert c.get("/messaging/channels").json()["whatsapp"]["ready"] is True
    r = c.delete("/messaging/whatsapp-qr").json()
    assert r["status"] == "disconnected" and r["phone"] == ""
    assert ("DELETE", f"/sessions/{org_id}", {}) in bridge.calls
    with scoped(org_id) as db:
        s = db.execute(select(ChannelSettings)).scalar_one()
        assert s.whatsapp_qr_status == "" and s.whatsapp_qr_phone == ""


def test_bridge_down_is_reported_not_crashing(bridge):
    make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    bridge.down = True
    assert c.get("/messaging/whatsapp-qr").json()["status"] == "unreachable"
    r = c.post("/messaging/whatsapp-qr/start")
    assert r.status_code == 503 and r.json()["detail"] == "wa_bridge_unreachable"


def test_roles_viewer_sees_admin_links(bridge):
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    add_user(org_id, "v@clinic.sa", Role.viewer)
    v = login("v@clinic.sa")
    assert v.get("/messaging/whatsapp-qr").status_code == 200
    assert v.post("/messaging/whatsapp-qr/start").status_code == 403
    assert v.delete("/messaging/whatsapp-qr").status_code == 403


def _link(c, bridge, org_id):
    c.post("/messaging/whatsapp-qr/start")
    bridge.link(org_id)
    assert c.get("/messaging/whatsapp-qr").json()["status"] == "connected"


def test_outgoing_goes_through_qr_without_24h_window(bridge, monkeypatch, at):
    monkeypatch.setattr(get_settings(), "messaging_transport", "live")
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    _link(c, bridge, org_id)
    cid = _contact(org_id)
    # No inbound message ever: the Cloud API would refuse free text, the linked phone does not.
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "body": "أهلاً"})
    assert r.json()["status"] == "sent", r.json()
    assert r.json()["provider"] == "whatsapp_qr"
    sent = [x for x in bridge.calls if x[1].endswith("/send")]
    assert sent[-1][2] == {"to": "966501112233", "text": "أهلاً"}
    assert c.get(f"/inbox/conversations/{cid}").json()["whatsapp_window_open"] is True
    assert not FAKE_OUTBOX.items


def test_falls_back_to_cloud_api_when_qr_fails(bridge, monkeypatch, at):
    monkeypatch.setattr(get_settings(), "messaging_transport", "live")
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    _link(c, bridge, org_id)
    with scoped(org_id) as db:
        db.add(
            ApiKey(
                provider="whatsapp_cloud",
                encrypted_key=encrypt("tok-123456"),
                config={"phone_number_id": "1234"},
            )
        )
        db.commit()
    sent_cloud = []

    def fake_cloud(key, config, msg, client=None):
        from app.messaging.channels import SendResult

        sent_cloud.append((key, msg.to))
        return SendResult(external_id="wamid.X", provider="whatsapp_cloud", from_addr="1234")

    monkeypatch.setattr("app.messaging.channels.send_whatsapp_cloud", fake_cloud)
    bridge.send_fails = True
    cid = _contact(org_id)
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "body": "Hi"})
    assert r.json()["status"] == "sent" and r.json()["provider"] == "whatsapp_cloud"
    assert sent_cloud == [("tok-123456", "+966501112233")]


def test_qr_unlinked_on_phone_marks_disconnected_and_reports_error(bridge, monkeypatch, at):
    monkeypatch.setattr(get_settings(), "messaging_transport", "live")
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    c = login("o@clinic.sa")
    _link(c, bridge, org_id)
    bridge.sessions[str(org_id)] = {"status": "disconnected"}  # the bridge lost the session
    cid = _contact(org_id)
    r = c.post(f"/inbox/conversations/{cid}/send", json={"channel": "whatsapp", "body": "Hi"})
    assert r.json()["status"] == "failed" and "wa_qr_not_linked" in r.json()["error"]
    with scoped(org_id) as db:
        assert db.execute(select(ChannelSettings)).scalar_one().whatsapp_qr_status == "disconnected"


def test_bridge_inbound_and_status_callbacks(client, bridge, at):
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    h = INTERNAL
    r = client.post(
        "/internal/wa-bridge/status",
        json={"company": str(org_id), "status": "connected", "phone": "966500000001"},
        headers=h,
    )
    assert r.status_code == 200
    r = client.post(
        "/internal/wa-bridge/inbound",
        json={"company": str(org_id), "id": "3EB0X", "from": "966501112233", "name": "سارة", "text": "مرحبا"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["received"] is True
    with scoped(org_id) as db:
        m = db.execute(select(Message).where(Message.direction == "in")).scalar_one()
        assert m.provider == "whatsapp_qr" and m.body == "مرحبا" and m.from_addr == "+966501112233"
        assert m.to_addr == "+966500000001"
    # Logged out from the phone: forgotten.
    client.post(
        "/internal/wa-bridge/status", json={"company": str(org_id), "status": "logged_out"}, headers=h
    )
    with scoped(org_id) as db:
        assert db.execute(select(ChannelSettings)).scalar_one().whatsapp_qr_phone == ""
    # Wrong token / unknown company.
    assert (
        client.post(
            "/internal/wa-bridge/status", json={"company": str(org_id), "status": "connected"}
        ).status_code
        == 401
    )
    r = client.post(
        "/internal/wa-bridge/status", json={"company": str(uuid.uuid4()), "status": "connected"}, headers=h
    )
    assert r.status_code == 404
