"""Google Workspace: OAuth connect, Calendar, Gmail, Contacts, Sheets, Drive backup (all on FakeGoogle)."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.google import oauth
from app.google.client import GoogleError, fake_google
from app.models import (
    ApiKey,
    BackupRun,
    Call,
    Contact,
    ContactEvent,
    GoogleConnection,
    Meeting,
    ProductService,
    Role,
)
from tests.calls_helpers import INTERNAL, RIYADH, local, scoped
from tests.google_helpers import CLIENT_ID, CLIENT_SECRET, connect, connected_org
from tests.helpers import add_user, login, make_org


@pytest.fixture
def fake_g():
    """A fresh in-memory Google for each test."""
    return fake_google(reset=True)


MON_9 = local(2026, 12, 14, 9)  # Monday 14 Dec 2026, 09:00 Riyadh


def _contact(c, name="Sara", phone="0551234567", email="sara@client.com"):
    r = c.post("/contacts", json={"full_name": name, "phone": phone, "email": email})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------------------------------------ connect
def test_setup_and_connect_flow(client, fake_g):
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    s = c.get("/google/status").json()
    assert s["configured"] is False and s["status"] == "not_connected"
    assert s["redirect_uri"].endswith("/api/google/oauth/callback")
    assert (
        c.post("/google/connect", json={"features": ["calendar"]}).json()["detail"] == "google_not_configured"
    )

    bad = c.put(
        "/google/client", json={"client_id": "not-a-google-id-at-all", "client_secret": CLIENT_SECRET}
    )
    assert bad.status_code == 422
    r = c.put("/google/client", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert r.status_code == 200 and r.json()["configured"] and r.json()["has_secret"]
    assert CLIENT_SECRET not in r.text

    url = c.post("/google/connect", json={"features": ["calendar"], "locale": "en"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == [CLIENT_ID] and q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    scopes = q["scope"][0].split()
    assert "https://www.googleapis.com/auth/calendar.events" in scopes
    assert not any("gmail" in s or "drive" in s for s in scopes)  # only what was asked for

    back = c.get(f"/google/oauth/callback?state={q['state'][0]}&code=good-code", follow_redirects=False)
    assert (
        back.status_code == 303 and back.headers["location"] == "/en/integrations?tab=google&google=connected"
    )
    s = c.get("/google/status").json()
    assert (
        s["status"] == "connected"
        and s["features"] == ["calendar"]
        and s["account_email"] == "owner@example.com"
    )
    with SessionLocal() as db:
        conn = db.execute(select(GoogleConnection)).scalar_one()
        assert conn.encrypted_refresh_token and "fake-refresh" not in conn.encrypted_refresh_token
        assert CLIENT_SECRET not in conn.encrypted_client_secret


def test_callback_rejects_bad_state_wrong_user_and_denied(client, fake_g):
    org_id, _ = make_org("Acme", "owner@acme.com")
    add_user(org_id, "admin2@acme.com", Role.admin)
    c = login("owner@acme.com")
    c.put("/google/client", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    url = c.post("/google/connect", json={"features": ["gmail"], "locale": "ar"}).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]

    r = c.get("/google/oauth/callback?state=forged&code=good-code", follow_redirects=False)
    assert "reason=state_invalid" in r.headers["location"]
    r = c.get(f"/google/oauth/callback?state={state}&error=access_denied", follow_redirects=False)
    assert r.headers["location"] == "/ar/integrations?tab=google&google=error&reason=access_denied"
    other = login("admin2@acme.com")  # a different person may not finish someone else's connect
    r = other.get(f"/google/oauth/callback?state={state}&code=good-code", follow_redirects=False)
    assert "reason=state_invalid" in r.headers["location"]
    r = c.get(f"/google/oauth/callback?state={state}&code=bad-code", follow_redirects=False)
    assert "reason=exchange_failed" in r.headers["location"]
    assert c.get("/google/status").json()["status"] == "not_connected"


def test_partial_grant_switches_on_only_granted_features(client, fake_g):
    fake_g.granted_scope = "openid https://www.googleapis.com/auth/contacts.readonly"
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    r = connect(c, ["contacts", "gmail"])
    assert "google=partial" in r.headers["location"]
    assert c.get("/google/status").json()["features"] == ["contacts"]
    assert c.post("/google/gmail/poll").json()["detail"] == "google_feature_off"


def test_roles_and_company_isolation(client, fake_g):
    org_id, c = connected_org()
    add_user(org_id, "agent@acme.com", Role.agent)
    agent = login("agent@acme.com")
    assert (
        agent.put("/google/client", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}).status_code
        == 403
    )
    assert agent.post("/google/connect", json={"features": ["calendar"]}).status_code == 403
    assert agent.post("/google/disconnect").status_code == 403
    make_org("Other", "owner@other.com")
    other = login("owner@other.com")
    s = other.get("/google/status").json()
    assert s["status"] == "not_connected" and s["client_id"] == ""
    assert other.get("/calendar/meetings").json() == []


def test_token_refresh_and_reconnect_needed(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    at(MON_9 + timedelta(hours=2))  # access token expired → refreshed silently
    assert c.post("/google/calendar/sync").status_code == 200
    assert "refresh" in fake_g.calls
    fake_g.refresh_fails = True
    at(MON_9 + timedelta(hours=4))
    r = c.post("/google/calendar/sync")
    assert r.status_code == 409 and r.json()["detail"] == "google_reconnect_needed"
    s = c.get("/google/status").json()
    assert s["status"] == "error" and s["last_error"] == "reconnect_needed"
    # Pressing Connect again fixes it.
    fake_g.refresh_fails = False
    assert "google=connected" in connect(c).headers["location"]
    assert c.get("/google/status").json()["status"] == "connected"


def test_disconnect_revokes_and_forgets_tokens(client, fake_g):
    _, c = connected_org()
    s = c.post("/google/disconnect").json()
    assert s["status"] == "not_connected" and s["features"] == [] and s["configured"]
    assert fake_g.revoked
    with SessionLocal() as db:
        conn = db.execute(select(GoogleConnection)).scalar_one()
        assert conn.encrypted_refresh_token == "" and conn.encrypted_access_token == ""
    assert c.post("/google/calendar/sync").json()["detail"] == "google_not_connected"
    assert c.delete("/google/client").status_code == 204
    assert c.get("/google/status").json()["configured"] is False


def test_platform_wide_client_is_used_when_company_has_none(client, fake_g, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "google_client_id", CLIENT_ID)
    monkeypatch.setattr(get_settings(), "google_client_secret", CLIENT_SECRET)
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    s = c.get("/google/status").json()
    assert s["configured"] and s["uses_platform_client"]
    url = c.post("/google/connect", json={"features": ["sheets"]}).json()["url"]
    assert CLIENT_ID in url


# ------------------------------------------------------------------------------------------ calendar
def _plain_hours(c, **extra):
    """Predictable bookable hours for the tests: Sun-Thu 09:00-17:00, 30 min, 60 min notice."""
    body = {"buffer_minutes": 0, "avoid_prayer": False, "min_notice_minutes": 60, **extra}
    r = c.put("/calendar/settings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _starts(c, day: str) -> list[str]:
    r = c.get("/calendar/slots", params={"start": day, "days": 1})
    assert r.status_code == 200, r.text
    return [
        datetime.fromisoformat(s["start"]).astimezone(RIYADH).strftime("%H:%M") for s in r.json()["slots"]
    ]


def test_connecting_calendar_switches_the_provider_and_back(client, fake_g):
    _, c = connected_org()
    assert c.get("/calendar/settings").json()["provider"] == "google"
    assert c.get("/google/status").json()["calendar"]["provider"] == "google"
    c.post("/google/disconnect")
    assert c.get("/calendar/settings").json()["provider"] == "builtin"
    # Connecting without the Calendar feature keeps the built-in calendar.
    assert "google=connected" in connect(c, ["gmail"]).headers["location"]
    assert c.get("/calendar/settings").json()["provider"] == "builtin"


def test_free_slots_include_google_busy_times(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    _plain_hours(c)
    fake_g.add_google_event("Dentist", local(2026, 12, 14, 10), local(2026, 12, 14, 11))
    starts = _starts(c, "2026-12-14")
    # 60 min notice → first slot 10:00, but 10:00-11:00 is busy in Google.
    assert "09:30" not in starts and "10:00" not in starts and "10:30" not in starts and starts[0] == "11:00"
    assert starts[-1] == "16:30"  # 30-minute meetings end by 17:00
    assert "freebusy" in fake_g.calls


def test_book_through_google_with_meet_link_then_move_and_cancel(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    _plain_hours(c)
    cid = _contact(c)
    start = local(2026, 12, 14, 13).isoformat()
    r = c.post(
        "/calendar/meetings",
        json={"starts_at": start, "contact_id": cid, "duration_minutes": 60, "confirm": False},
    )
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["meet_url"].startswith("https://meet.google.com/") and m["provider"] == "google"
    assert m["html_link"].startswith("https://calendar.google.com/") and m["attendees"] == ["sara@client.com"]
    assert m["contact_name"] == "Sara" and m["booked_by"] == "user"
    ev = next(iter(fake_g.events.values()))
    assert ev["attendees"] == [{"email": "sara@client.com"}]
    assert ev["extendedProperties"]["private"]["nida_meeting_id"] == m["id"]
    assert ev["conferenceData"]["createRequest"]["conferenceSolutionKey"]["type"] == "hangoutsMeet"
    clash = c.post("/calendar/meetings", json={"starts_at": local(2026, 12, 14, 13, 30).isoformat()})
    assert clash.status_code == 409 and clash.json()["detail"] == "slot_unavailable"
    timeline = c.get(f"/contacts/{cid}").json()["events"]
    assert any(e["kind"] == "meeting" and e["body"] == m["meet_url"] for e in timeline)
    summary = c.get("/dashboard/summary").json()
    assert summary["meetings_booked"] == 1 and summary["calendar_connected"] is True
    assert summary["meetings_today"] == 1  # 13:00 today
    # A new time moves the Google event too.
    moved = c.patch(f"/calendar/meetings/{m['id']}", json={"starts_at": local(2026, 12, 15, 10).isoformat()})
    assert moved.status_code == 200, moved.text
    assert fake_g.events[ev["id"]]["start"]["dateTime"].startswith("2026-12-15T10:00")
    r = c.patch(f"/calendar/meetings/{m['id']}", json={"status": "canceled"})
    assert r.status_code == 200 and r.json()["status"] == "canceled"
    assert fake_g.events[ev["id"]]["status"] == "cancelled"
    assert any(e["kind"] == "meeting_canceled" for e in c.get(f"/contacts/{cid}").json()["events"])
    assert c.get("/calendar/meetings").json() == []


def test_google_down_means_no_booking_not_a_double_booking(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    _plain_hours(c)
    fake_g.fail_next = GoogleError(503, "backendError")
    r = c.get("/calendar/slots", params={"start": "2026-12-14", "days": 1})
    assert r.status_code == 409 and r.json()["detail"] == "calendar_unavailable"
    with SessionLocal() as db:
        assert db.execute(select(Meeting)).scalars().all() == []


def test_two_way_sync_moves_cancels_and_mirrors(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    _plain_hours(c)
    m = c.post(
        "/calendar/meetings", json={"starts_at": local(2026, 12, 15, 10).isoformat(), "confirm": False}
    ).json()
    assert c.post("/google/calendar/sync").status_code == 200  # first full sync
    ev = fake_g.events[next(iter(fake_g.events))]
    ev["start"] = {"dateTime": local(2026, 12, 15, 14).isoformat()}
    ev["end"] = {"dateTime": local(2026, 12, 15, 14, 30).isoformat()}
    fake_g.changes.append(ev["id"])
    fake_g.add_google_event("Team lunch", local(2026, 12, 16, 12), local(2026, 12, 16, 13))
    stats = c.post("/google/calendar/sync").json()
    assert stats == {"created": 1, "updated": 1, "canceled": 0}
    rows = {x["title"]: x for x in c.get("/calendar/meetings", params={"start": MON_9.isoformat()}).json()}
    moved = next(x for x in rows.values() if x["id"] == m["id"])
    assert moved["starts_at"].startswith("2026-12-15T11:00")  # 14:00 Riyadh = 11:00 UTC
    assert rows["Team lunch"]["booked_by"] == "google" and rows["Team lunch"]["provider"] == "google"
    # Cancelled in Google → canceled here.
    fake_g.events[ev["id"]]["status"] = "cancelled"
    fake_g.changes.append(ev["id"])
    assert c.post("/google/calendar/sync").json()["canceled"] == 1
    # Expired sync token → full sync again, no duplicates.
    with scoped_conn() as (db, conn):
        conn.calendar = {**conn.calendar, "sync_token": "expired"}
        db.commit()
    assert c.post("/google/calendar/sync").status_code == 200
    listed = c.get("/calendar/meetings", params={"start": MON_9.isoformat()}).json()
    assert len([x for x in listed if x["title"] == "Team lunch"]) == 1
    # Google-made events block those times for the AI and the team.
    starts = _starts(c, "2026-12-16")
    assert "12:00" not in starts and "12:30" not in starts


class scoped_conn:  # noqa: N801 - tiny context helper
    def __enter__(self):
        self.db = SessionLocal()
        return self.db, self.db.execute(select(GoogleConnection)).scalar_one()

    def __exit__(self, *a):
        self.db.close()


def test_google_calendar_settings(client, fake_g, at):
    at(MON_9)
    _, c = connected_org()
    _plain_hours(c)
    r = c.patch("/google/settings", json={"calendar": {"add_meet": False, "calendar_id": "team@example.com"}})
    assert r.status_code == 200 and r.json()["calendar"]["add_meet"] is False
    m = c.post(
        "/calendar/meetings", json={"starts_at": local(2026, 12, 14, 13).isoformat(), "confirm": False}
    ).json()
    assert m["meet_url"] == "" and m["provider"] == "google"
    assert c.patch("/google/settings", json={"calendar": {"calendar_id": ""}}).status_code == 422


def test_without_google_meetings_are_kept_in_nida(client, fake_g, at):
    at(MON_9)
    make_org("Acme", "owner@acme.com")
    c = login("owner@acme.com")
    _plain_hours(c)
    r = c.post(
        "/calendar/meetings", json={"starts_at": local(2026, 12, 14, 13).isoformat(), "confirm": False}
    )
    assert r.status_code == 201 and r.json()["provider"] == "builtin" and r.json()["meet_url"] == ""
    assert fake_g.calls == []


# ------------------------------------------------------------------------------------------ gmail
def test_gmail_send_and_replies_into_timeline(client, fake_g):
    _, c = connected_org()
    cid = _contact(c)
    r = c.post("/google/gmail/send", json={"contact_id": cid, "subject": "Your offer", "body": "Hello Sara"})
    assert r.status_code == 201, r.text
    sent = fake_g.sent[0]
    assert b"Subject: Your offer" in sent["raw"] and b"sara@client.com" in sent["raw"]
    thread = r.json()["thread_id"]
    fake_g.add_inbox(
        "Sara <Sara@Client.com>",
        "Re: Your offer",
        "Yes please call me.\n\nOn Mon, Acme wrote:\n> Hello Sara",
        thread,
    )
    fake_g.add_inbox("Spam <spam@else.com>", "Win", "Buy now")
    stats = c.post("/google/gmail/poll").json()
    assert stats["added"] == 1
    assert c.post("/google/gmail/poll").json()["added"] == 0  # no duplicates
    events = c.get(f"/contacts/{cid}").json()["events"]
    kinds = [e["kind"] for e in events]
    assert "email_out" in kinds and "email_in" in kinds
    reply = next(e for e in events if e["kind"] == "email_in")
    assert reply["body"] == "Yes please call me."
    msgs = c.get("/google/gmail/messages", params={"contact_id": cid}).json()
    assert [m["direction"] for m in msgs] == ["in", "out"]
    # Next email goes into the same thread.
    c.post("/google/gmail/send", json={"contact_id": cid, "subject": "Re: Your offer", "body": "Sure"})
    assert fake_g.sent[1]["threadId"] == thread


def test_gmail_needs_email_and_feature(client, fake_g):
    _, c = connected_org(features=["calendar"])
    cid = _contact(c, email=None)
    r = c.post("/google/gmail/send", json={"contact_id": cid, "subject": "x", "body": "y"})
    assert r.status_code == 409 and r.json()["detail"] == "google_feature_off"
    _, c2 = connected_org("Beta", "owner@beta.com")
    cid2 = _contact(c2, email=None)
    r = c2.post("/google/gmail/send", json={"contact_id": cid2, "subject": "x", "body": "y"})
    assert r.status_code == 422 and r.json()["detail"] == "contact_has_no_email"


# ------------------------------------------------------------------------------------------ contacts
def test_google_contacts_import_merges(client, fake_g):
    _, c = connected_org()
    fake_g.people = [
        {
            "names": [{"displayName": "Khalid Ali"}],
            "phoneNumbers": [{"value": "055 123 4567", "type": "mobile"}, {"value": "0112345678"}],
            "emailAddresses": [{"value": "khalid@x.com"}],
            "organizations": [{"name": "Ali Trading"}],
        },
        {"names": [{"displayName": "No Contact Info"}]},
        {"names": [{"displayName": "Mona"}], "emailAddresses": [{"value": "mona@x.com"}]},
    ]
    p = c.post("/google/contacts/preview").json()
    assert p["total"] == 2 and p["with_phone"] == 1 and p["with_email"] == 2
    r = c.post("/google/contacts/import", json={"tag": "google"})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2
    page = c.get("/contacts").json()
    khalid = next(x for x in page["items"] if x["full_name"] == "Khalid Ali")
    assert khalid["phone"] == "+966551234567"
    again = c.post("/google/contacts/import", json={}).json()
    assert again["created"] == 0 and again["updated"] == 2


# ------------------------------------------------------------------------------------------ sheets
SHEET = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


def test_leads_sheet_preview_link_and_auto_sync(client, fake_g, internal_token):
    _, c = connected_org()
    fake_g.sheets[SHEET] = {
        "title": "Leads Dec",
        "tabs": {"Sheet1": [["الاسم", "الجوال", "المدينة"], ["أحمد", "0501112222", "جدة"]]},
    }
    url = f"https://docs.google.com/spreadsheets/d/{SHEET}/edit#gid=0"
    p = c.post("/google/sheets/preview", json={"url": url, "kind": "leads"}).json()
    assert p["title"] == "Leads Dec" and p["mapping"]["الجوال"] == "phone" and p["row_count"] == 1
    r = c.post("/google/sheets", json={"url": url, "kind": "leads", "mapping": p["mapping"], "tag": "sheet"})
    assert r.status_code == 201, r.text
    link = r.json()
    assert link["last_status"] == "ok" and link["last_stats"]["created"] == 1
    fake_g.sheets[SHEET]["tabs"]["Sheet1"].append(["سارة", "0503334444", "الرياض"])
    # Not due yet (interval 60 min) → nothing; force due by moving last sync back.
    with SessionLocal() as db:
        from app.models import GoogleSheetSync

        row = db.get(GoogleSheetSync, link["id"])
        row.last_synced_at = row.last_synced_at - timedelta(hours=2)
        db.commit()
    res = client.post("/internal/google/tick", headers=INTERNAL).json()
    assert res["orgs"][0]["sheets"][0]["created"] == 1
    assert c.get("/contacts").json()["total"] == 2


def test_products_sheet_live_price_sync(client, fake_g):
    org_id, c = connected_org()
    fake_g.sheets[SHEET] = {
        "title": "Prices",
        "tabs": {
            "Menu": [
                ["Product", "Price", "Available"],
                ["Whitening", "1,200 SAR", "yes"],
                ["Cleaning", "٣٥٠", "yes"],
                ["Old item", "99", "no"],
            ]
        },
    }
    p = c.post("/google/sheets/preview", json={"url": SHEET, "kind": "products", "sheet_name": "Menu"}).json()
    assert p["mapping"] == {"Product": "name", "Price": "price", "Available": "active"}
    link = c.post(
        "/google/sheets",
        json={"url": SHEET, "kind": "products", "sheet_name": "Menu", "mapping": p["mapping"]},
    ).json()
    assert link["last_stats"] == {"created": 3, "updated": 0, "deactivated": 0, "skipped": 0}
    with scoped(org_id) as db:
        prices = {x.name: (x.price_sar, x.is_active) for x in db.execute(select(ProductService)).scalars()}
    assert str(prices["Whitening"][0]) == "1200.00" and str(prices["Cleaning"][0]) == "350.00"
    assert prices["Old item"][1] is False
    # Owner changes a price and deletes a row in the sheet → next sync updates what the AI says.
    fake_g.sheets[SHEET]["tabs"]["Menu"] = [["Product", "Price", "Available"], ["Whitening", "999", "yes"]]
    synced = c.post(f"/google/sheets/{link['id']}/sync").json()
    assert synced["last_stats"]["updated"] == 1 and synced["last_stats"]["deactivated"] == 1
    from app.models import Agent, Org
    from app.services.agent_prompt import _workspace_text

    with scoped(org_id) as db:
        text = _workspace_text(db)
        assert "Whitening" in text and "999" in text and "Cleaning" not in text
        assert db.get(Org, org_id) and Agent  # imports used
    assert c.delete(f"/google/sheets/{link['id']}").status_code == 204
    with scoped(org_id) as db:
        kept = db.execute(select(ProductService).where(ProductService.name == "Whitening")).scalar_one()
        assert kept.source == "manual" and kept.external_key is None


def test_sheet_errors(client, fake_g):
    _, c = connected_org()
    assert (
        c.post("/google/sheets/preview", json={"url": "https://example.com/nope"}).json()["detail"]
        == "invalid_sheet_url"
    )
    r = c.post("/google/sheets/preview", json={"url": SHEET})
    assert r.status_code == 404 and r.json()["detail"] == "google_sheet_not_found"
    fake_g.sheets[SHEET] = {"title": "T", "tabs": {"A": [["Name", "Note"], ["x", "y"]]}}
    r = c.post("/google/sheets", json={"url": SHEET, "kind": "leads", "mapping": {"Name": "full_name"}})
    assert r.json()["detail"] == "phone_or_email_column_required"
    fake_g.fail_next = GoogleError(403, "PERMISSION_DENIED")
    r = c.post("/google/sheets/preview", json={"url": SHEET})
    assert r.status_code == 403 and r.json()["detail"] == "google_no_access"


# ------------------------------------------------------------------------------------------ backup
def test_drive_backup_only_this_company_no_secrets_and_retention(client, fake_g, tmp_path, monkeypatch, at):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "recordings_dir", str(tmp_path))
    at(MON_9)
    org_id, c = connected_org()
    _contact(c, name="Mine")
    c.post("/integrations/keys", json={"provider": "gemini", "key": "AIzaSySECRETKEY123456"})
    _, other = connected_org("Other", "owner@other.com")
    _contact(other, name="NotMine", phone="0559998888", email="x@other.com")
    # A call with a recording.
    from app.calls import recordings

    with scoped(org_id) as db:
        call = Call(direction="out", status="completed", remote_number="+966551234567")
        db.add(call)
        db.flush()
        rel, size = recordings.save(org_id, call.id, b"RIFF....WAVEfmt ", MON_9)
        call.recording_path, call.recording_bytes = rel, size
        db.commit()
    assert (
        c.patch("/google/settings", json={"drive": {"enabled": True, "retention_days": 30}}).status_code
        == 200
    )
    run = c.post("/google/backup/run").json()
    assert run["status"] == "ok", run
    assert run["recordings_uploaded"] == 1 and run["rows"] > 0
    files = [f for f in fake_g.files.values() if f["name"].endswith(".zip")]
    assert len(files) == 1
    zf = zipfile.ZipFile(io.BytesIO(files[0]["data"]))
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["format"] == "nida-org-backup" and manifest["org_id"] == str(org_id)
    contacts = zf.read("contacts.jsonl").decode()
    assert "Mine" in contacts and "NotMine" not in contacts
    everything = b"".join(zf.read(n) for n in zf.namelist() if n.endswith(".jsonl"))
    assert b"password_hash" not in everything and b"encrypted_key" not in everything
    assert b"AIzaSy" not in everything and b"encrypted_refresh_token" not in everything
    # Second run: recording not uploaded twice; an old backup file is deleted by retention.
    old = next(iter(fake_g.files.values()))
    data_folder = files[0]["parent"]
    fake_g.files["oldfile"] = {
        "id": "oldfile",
        "name": "nida-backup-old.zip",
        "parent": data_folder,
        "createdTime": "2026-10-01T00:00:00Z",
    }
    run2 = c.post("/google/backup/run").json()
    assert run2["recordings_uploaded"] == 0 and run2["deleted_old"] == 1 and "oldfile" not in fake_g.files
    assert old
    runs = c.get("/google/backup/runs").json()
    assert len(runs) == 2 and runs[0]["trigger"] == "manual"


def test_nightly_backup_runs_once_per_night(client, fake_g, at, internal_token):
    at(local(2026, 12, 14, 1))
    _, c = connected_org()
    c.patch("/google/settings", json={"drive": {"enabled": True, "hour": 2}})
    assert (
        client.post("/internal/google/backup/run", headers=INTERNAL).json()["backups"] == []
    )  # 01:00: too early
    at(local(2026, 12, 14, 2, 5))
    res = client.post("/internal/google/backup/run", headers=INTERNAL).json()["backups"]
    assert len(res) == 1 and res[0]["status"] == "ok"
    at(local(2026, 12, 14, 3))
    assert client.post("/internal/google/backup/run", headers=INTERNAL).json()["backups"] == []
    with SessionLocal() as db:
        assert db.execute(select(BackupRun)).scalars().all()[0].trigger == "nightly"


def test_backup_needs_drive_feature(client, fake_g):
    _, c = connected_org(features=["calendar"])
    r = c.post("/google/backup/run").json()
    assert r["status"] == "error" and r["error"] == "google_feature_off"


# ------------------------------------------------------------------------------------------ internal
def test_internal_tick_and_ai_booking_through_google(client, fake_g, at, internal_token):
    at(MON_9)
    org_id, c = connected_org()
    _plain_hours(c)
    cid = _contact(c)
    assert client.post("/internal/google/tick").status_code == 401
    res = client.post("/internal/google/tick", headers=INTERNAL).json()
    assert res["orgs"][0]["calendar"] == {"created": 0, "updated": 0, "canceled": 0}
    assert res["orgs"][0]["gmail"]["added"] == 0
    with scoped(org_id) as db:
        call = Call(contact_id=uuid.UUID(cid), status="in_progress", remote_number="+966500000000")
        db.add(call)
        db.commit()
        call_id = str(call.id)
    slots = client.post(
        "/internal/agent-tools/free-slots", headers=INTERNAL, json={"call_id": call_id, "day": "2026-12-14"}
    ).json()["slots"]
    first = slots[0]["start"]
    r = client.post(
        "/internal/agent-tools/book-meeting", headers=INTERNAL, json={"call_id": call_id, "start": first}
    )
    assert r.json()["ok"] is True, r.json()
    assert r.json()["meet_url"].startswith("https://meet.google.com/")
    with scoped(org_id) as db:
        m = db.execute(select(Meeting)).scalar_one()
        assert m.booked_by == "ai" and m.provider == "google" and str(m.call_id) == call_id
        assert db.execute(select(ContactEvent).where(ContactEvent.kind == "meeting")).scalar_one()
    assert len(fake_g.events) == 1
    again = client.post(
        "/internal/agent-tools/book-meeting", headers=INTERNAL, json={"call_id": call_id, "start": first}
    )
    assert again.json()["ok"] is False and again.json()["error"] == "slot_unavailable"
    # The sync sees our own event and never duplicates it.
    client.post("/internal/google/tick", headers=INTERNAL)
    with scoped(org_id) as db:
        assert len(db.execute(select(Meeting)).scalars().all()) == 1


def test_refresh_failure_in_tick_is_recorded_not_raised(client, fake_g, at, internal_token):
    at(MON_9)
    _, c = connected_org()
    fake_g.refresh_fails = True
    at(MON_9 + timedelta(hours=3))
    res = client.post("/internal/google/tick", headers=INTERNAL).json()
    assert res["orgs"][0]["calendar"] == {"error": "google_reconnect_needed"}
    assert c.get("/google/status").json()["status"] == "error"
    # Error companies are skipped next time (they need a reconnect first).
    assert client.post("/internal/google/tick", headers=INTERNAL).json()["orgs"] == []


def test_require_reports_clear_codes(client, fake_g):
    make_org("Acme", "owner@acme.com")
    with SessionLocal() as db:
        from app.models import Org

        org = db.execute(select(Org)).scalar_one()
    with scoped(org.id) as db:
        try:
            oauth.require(db, "calendar")
        except oauth.GoogleUnavailable as exc:
            assert exc.code == "google_not_connected"
        assert db.execute(select(ApiKey)).scalars().all() == []
        assert db.execute(select(Contact)).scalars().all() == []
