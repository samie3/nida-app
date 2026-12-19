"""Phase 3: built-in calendar (slots, booking, AI tool, confirmations), reports + export, import fixes,
agent WhatsApp tool, live supervision tickets, daily report."""

import io
import uuid
from datetime import datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import select

from app.messaging.channels import FAKE_OUTBOX
from app.models import Call, ChannelSettings, Meeting, Message
from app.services.phone import normalize_phone
from tests.calls_helpers import INTERNAL, RIYADH, add_contacts, local, scoped
from tests.helpers import login, make_org

# Sunday 13 Dec 2026, 08:00 Riyadh (working day for the default Sun-Thu calendar)
SUNDAY = local(2026, 12, 13, 8, 0)


def test_saudi_phone_normalization():
    assert normalize_phone("0521234567") == "+966521234567"  # 052 (was rejected before Phase 3)
    assert normalize_phone("966521234567") == "+966521234567"
    assert normalize_phone("+966 52 123 4567") == "+966521234567"
    assert normalize_phone("011 234 5678") == "+966112345678"  # Riyadh landline
    assert normalize_phone("0126543210") == "+966126543210"  # Jeddah landline
    assert normalize_phone("013-123-4567") == "+966131234567"  # Eastern Province
    assert normalize_phone("٠٥٠١٢٣٤٥٦٧") == "+966501234567"
    assert normalize_phone("0191234567") is None
    assert normalize_phone("+14155550100") == "+14155550100"


def test_import_052_landline_and_consent_source(at):
    make_org("Imp", "o@imp.sa")
    c = login("o@imp.sa")
    csv = (
        "الاسم,الجوال,موافقة,مصدر الموافقة\n"
        "أحمد,0521234567,نعم,نموذج الموقع\n"
        "شركة,0112345678,,\n"
        "مكرر,+966521234567,,\n"
    ).encode()
    prev = c.post("/imports/preview", files={"file": ("leads.csv", csv, "text/csv")})
    assert prev.status_code == 200, prev.text
    mapping = prev.json()["mapping"]
    assert mapping["مصدر الموافقة"] == "consent_source"
    import json

    r = c.post(
        "/imports/commit",
        files={"file": ("leads.csv", csv, "text/csv")},
        data={"mapping": json.dumps(mapping)},
    )
    assert r.status_code == 200, r.text
    stats = r.json()
    assert stats["created"] == 2 and stats["merged_in_file"] == 1 and stats["invalid_phones"] == 0
    leads = c.get("/contacts?q=0521234567").json()
    cid = leads["items"][0]["id"] if leads["items"] else c.get("/contacts").json()["items"][0]["id"]
    detail = c.get(f"/contacts/{cid}").json()
    assert any(x["source"] == "نموذج الموقع" for x in detail["consents"])


def test_slots_booking_and_confirmation(at):
    at(SUNDAY)
    org_id, _ = make_org("Clinic", "o@clinic.sa")
    (cid,) = add_contacts(org_id, 1)
    c = login("o@clinic.sa")
    s = c.get("/calendar/settings").json()
    assert s["provider"] == "builtin" and sorted(s["days"]) == [0, 1, 2, 3, 6]
    slots = c.get("/calendar/slots", params={"start": "2026-12-13", "days": 1}).json()["slots"]
    assert slots, "expected free slots on Sunday"
    first = datetime.fromisoformat(slots[0]["start"])
    assert first.astimezone(RIYADH).hour >= 10  # 2 h minimum notice from 08:00
    # Dhuhr (~12:17 Jeddah) is avoided
    starts = [datetime.fromisoformat(x["start"]).astimezone(RIYADH) for x in slots]
    assert not any(t.hour == 12 and 10 <= t.minute <= 30 for t in starts)
    r = c.post("/calendar/meetings", json={"contact_id": cid, "starts_at": slots[0]["start"]})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["confirmation"]["channel"] == "whatsapp" or m["confirmation"]["tried"]
    # WhatsApp window closed (no inbound) -> falls back to SMS
    assert m["confirmation"]["channel"] == "sms"
    assert "تم تأكيد موعدك" in FAKE_OUTBOX.last("sms").body
    # double booking refused, slot disappears
    assert (
        c.post("/calendar/meetings", json={"contact_id": cid, "starts_at": slots[0]["start"]}).status_code
        == 409
    )
    after = c.get("/calendar/slots", params={"start": "2026-12-13", "days": 1}).json()["slots"]
    assert slots[0]["start"] not in [x["start"] for x in after]
    # Friday is not bookable by default; team can force it
    fri = local(2026, 12, 18, 11, 0).isoformat()
    assert c.post("/calendar/meetings", json={"starts_at": fri, "confirm": False}).status_code == 409
    assert (
        c.post(
            "/calendar/meetings", json={"starts_at": fri, "confirm": False, "allow_outside_hours": True}
        ).status_code
        == 201
    )
    # cancel
    assert (
        c.patch(f"/calendar/meetings/{m['id']}", json={"status": "canceled"}).json()["status"] == "canceled"
    )
    listed = c.get("/calendar/meetings", params={"start": SUNDAY.isoformat()}).json()
    assert m["id"] not in [x["id"] for x in listed]


def test_ai_book_meeting_tool_and_whatsapp_tool(client, internal_token, at):
    at(SUNDAY)
    org_id, _ = make_org("Realty", "o@realty.sa")
    (cid,) = add_contacts(org_id, 1)
    with scoped(org_id) as db:
        call = Call(contact_id=uuid.UUID(cid), status="in_progress", remote_number="+966500000000")
        db.add(call)
        db.commit()
        call_id = str(call.id)
    slots = client.post(
        "/internal/agent-tools/free-slots", headers=INTERNAL, json={"call_id": call_id}
    ).json()["slots"]
    r = client.post(
        "/internal/agent-tools/book-meeting",
        headers=INTERNAL,
        json={"call_id": call_id, "start": slots[1]["start"]},
    )
    assert r.json()["ok"] is True, r.json()
    again = client.post(
        "/internal/agent-tools/book-meeting",
        headers=INTERNAL,
        json={"call_id": call_id, "start": slots[1]["start"]},
    )
    assert again.json()["ok"] is False and again.json()["alternatives"]
    with scoped(org_id) as db:
        m = db.execute(select(Meeting)).scalar_one()
        assert m.booked_by == "ai" and str(m.call_id) == call_id
    # WhatsApp mid-call: window closed and no template -> SMS fallback
    w = client.post(
        "/internal/agent-tools/send-whatsapp",
        headers=INTERNAL,
        json={"call_id": call_id, "text": "موقعنا: https://maps.example"},
    )
    assert w.json()["ok"] is True and w.json()["channel"] == "sms"
    with scoped(org_id) as db:
        assert (
            db.execute(select(Message).where(Message.sent_by == "ai", Message.channel == "sms"))
            .scalars()
            .all()
        )


def test_reports_overview_and_export(at):
    at(SUNDAY)
    org_id, _ = make_org("Rep", "o@rep.sa")
    a, b = add_contacts(org_id, 2)
    with scoped(org_id) as db:
        db.add(Call(contact_id=uuid.UUID(a), status="completed", outcome="meeting", answered_at=SUNDAY,
                    duration_seconds=120, remote_number="+966500000001", summary="=HYPERLINK(bad)", created_at=SUNDAY))  # fmt: skip
        db.add(
            Call(
                contact_id=uuid.UUID(b), status="no_answer", remote_number="+966500000002", created_at=SUNDAY
            )
        )
        db.commit()
    c = login("o@rep.sa")
    r = c.get("/reports/overview", params={"start": "2026-12-01", "end": "2026-12-13"}).json()
    assert r["totals"]["calls"] == 2 and r["totals"]["answered"] == 1 and r["totals"]["connect_rate"] == 0.5
    assert r["outcomes"]["meeting"] == 1
    assert len(r["days"]) == 13
    csv = c.get("/reports/export", params={"start": "2026-12-01", "end": "2026-12-13"})
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    text = csv.content.decode("utf-8-sig")
    assert "'=HYPERLINK(bad)" in text  # formula injection neutralised
    x = c.get(
        "/reports/export",
        params={"format": "xlsx", "kind": "summary", "start": "2026-12-01", "end": "2026-12-13"},
    )
    ws = load_workbook(io.BytesIO(x.content)).active
    assert [cell.value for cell in ws[1]] == ["date", "calls", "answered", "connect_rate", "meetings"]
    # other org sees nothing
    make_org("Other", "o@other.sa")
    assert login("o@other.sa").get("/reports/overview").json()["totals"]["calls"] == 0


def test_daily_report(client, internal_token, at):
    at(local(2026, 12, 13, 21, 5))
    org_id, _ = make_org("Daily", "o@daily.sa")
    with scoped(org_id) as db:
        db.add(ChannelSettings(daily_report_enabled=True, daily_report_hour=21,
                               daily_report_whatsapp=["+966501234567"], daily_report_emails=["boss@daily.sa"]))  # fmt: skip
        db.commit()
    r = client.post("/internal/reports/daily/tick", headers=INTERNAL).json()
    assert r["reports"] == 1
    assert "التقرير اليومي" in FAKE_OUTBOX.last("whatsapp").body
    assert FAKE_OUTBOX.last("email").to == "boss@daily.sa"
    assert client.post("/internal/reports/daily/tick", headers=INTERNAL).json().get("reports", 0) == 0


def test_supervise_ticket(client, internal_token, at):
    org_id, _ = make_org("Sup", "o@sup.sa")
    (cid,) = add_contacts(org_id, 1)
    with scoped(org_id) as db:
        live = Call(contact_id=uuid.UUID(cid), status="in_progress", remote_number="+966500000000")
        done = Call(contact_id=uuid.UUID(cid), status="completed", remote_number="+966500000000")
        db.add_all([live, done])
        db.commit()
        live_id, done_id = str(live.id), str(done.id)
    c = login("o@sup.sa")
    r = c.post(f"/calls/{live_id}/supervise", json={"mode": "takeover"})
    assert r.status_code == 200, r.text
    assert r.json()["ws_url"].endswith("/ws/supervise")
    assert c.post(f"/calls/{done_id}/supervise", json={"mode": "listen"}).status_code == 409
    res = client.post(
        "/internal/supervise/resolve", headers=INTERNAL, json={"ticket": r.json()["ticket"]}
    ).json()
    assert res["call_id"] == live_id and res["mode"] == "takeover"
    bad = client.post("/internal/supervise/resolve", headers=INTERNAL, json={"ticket": "x" * 20})
    assert bad.status_code == 401
    make_org("Spy", "o@spy.sa")
    assert login("o@spy.sa").post(f"/calls/{live_id}/supervise", json={"mode": "listen"}).status_code == 404
    _ = timedelta
