"""Checklist 8.4: export the Reports overview / per-campaign / per-day tables to a Google Sheet."""

import uuid

import pytest

from app.google.client import GoogleError, fake_google
from app.google.oauth import DRIVE_FILE, scopes_for
from app.models import Call, GoogleConnection, Role
from tests.calls_helpers import add_campaign, add_contacts, local, scoped
from tests.google_helpers import connect, connected_org
from tests.helpers import add_user, login, make_org

SUNDAY = local(2026, 12, 13, 8, 0)
RANGE = {"start": "2026-12-01", "end": "2026-12-13"}


@pytest.fixture
def fake_g():
    return fake_google(reset=True)


def _calls(org_id):
    a, b = add_contacts(org_id, 2)
    camp = add_campaign(org_id, [a, b])
    with scoped(org_id) as db:
        db.add(Call(contact_id=uuid.UUID(a), campaign_id=uuid.UUID(camp), status="completed", outcome="meeting",
                    answered_at=SUNDAY, duration_seconds=120, remote_number="+966500000001", created_at=SUNDAY))  # fmt: skip
        db.add(Call(contact_id=uuid.UUID(b), campaign_id=uuid.UUID(camp), status="no_answer",
                    remote_number="+966500000002", summary="=HYPERLINK(bad)", created_at=SUNDAY))  # fmt: skip
        db.commit()
    return camp


def test_sheets_connect_asks_for_drive_file_but_import_does_not_need_it():
    assert DRIVE_FILE in scopes_for(["sheets"])


def test_export_creates_sheet_then_updates_the_same_one(client, fake_g, at):
    at(SUNDAY)
    org_id, c = connected_org(features=["sheets"])
    _calls(org_id)
    assert c.get("/google/reports/export").json()["spreadsheet_id"] is None

    r = c.post("/google/reports/export", json={**RANGE, "locale": "en"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["created"] is True and res["tabs"] == ["Overview", "Campaigns", "Days"]
    sid = res["spreadsheet_id"]
    assert res["url"] == f"https://docs.google.com/spreadsheets/d/{sid}/edit"
    tabs = fake_g.sheets[sid]["tabs"]
    overview = {row[0]: row[1] for row in tabs["Overview"][1:]}
    assert overview["Calls"] == 2 and overview["Answered"] == 1 and overview["Connect rate %"] == 50.0
    assert overview["Meetings booked"] == 0 and overview["Period"] == "2026-12-01 → 2026-12-13"
    assert tabs["Campaigns"][0][0] == "Campaign"
    assert tabs["Campaigns"][1] == ["Test", 2, 1, 50.0, 1, 2.0]
    assert len(tabs["Days"]) == 1 + 13 and tabs["Days"][13] == ["2026-12-13", 2, 1, 50.0, 0]
    assert fake_g.sheets[sid]["rtl"] is False

    # Second export (Arabic, filtered) writes into the same spreadsheet: new Arabic tabs, nothing new created.
    camp_id = c.get("/reports/filters").json()["campaigns"][0]["id"]
    r2 = c.post("/google/reports/export", json={**RANGE, "locale": "ar", "campaign_id": camp_id}).json()
    assert r2["spreadsheet_id"] == sid and r2["created"] is False
    assert fake_g.calls.count("create_spreadsheet") == 1
    ar = fake_g.sheets[sid]["tabs"]["نظرة عامة"]
    assert ar[0] == ["البند", "القيمة"] and ar[2] == ["المكالمات", 2]
    status = c.get("/google/reports/export").json()
    assert status["spreadsheet_id"] == sid and status["last_status"] == "ok"

    # The export spreadsheet is not an import link: not listed, never synced by the tick.
    assert c.get("/google/sheets").json() == []

    # Explicit "new" makes another spreadsheet and remembers it.
    r3 = c.post("/google/reports/export", json={**RANGE, "target": "new"}).json()
    assert r3["created"] is True and r3["spreadsheet_id"] != sid
    assert fake_g.sheets[r3["spreadsheet_id"]]["rtl"] is True  # Arabic default → right-to-left tabs
    assert c.get("/google/reports/export").json()["spreadsheet_id"] == r3["spreadsheet_id"]


def test_export_recreates_a_deleted_sheet_and_chosen_sheet_rules(client, fake_g, at):
    at(SUNDAY)
    org_id, c = connected_org(features=["sheets"])
    first = c.post("/google/reports/export", json=RANGE).json()["spreadsheet_id"]
    del fake_g.sheets[first]  # owner deleted it in Google Drive
    again = c.post("/google/reports/export", json=RANGE).json()
    assert again["created"] is True and again["spreadsheet_id"] != first

    # A chosen sheet Nida created earlier works.
    chosen = c.post("/google/reports/export", json={**RANGE, "target": "new"}).json()["spreadsheet_id"]
    url = f"https://docs.google.com/spreadsheets/d/{chosen}/edit#gid=0"
    r = c.post("/google/reports/export", json={**RANGE, "target": "sheet", "url": url})
    assert r.status_code == 200 and r.json()["spreadsheet_id"] == chosen and r.json()["created"] is False

    # Someone else's spreadsheet (not created by Nida) → clear message, nothing created instead.
    other = "1OtherPersonsSheet000000000000000"
    fake_g.sheets[other] = {"title": "Not ours", "tabs": {"Sheet1": []}}
    n = fake_g.calls.count("create_spreadsheet")
    r = c.post("/google/reports/export", json={**RANGE, "target": "sheet", "url": other})
    assert r.status_code == 403 and r.json()["detail"] == "google_sheet_not_writable"
    assert fake_g.calls.count("create_spreadsheet") == n and fake_g.sheets[other]["tabs"] == {"Sheet1": []}
    r = c.post("/google/reports/export", json={**RANGE, "target": "sheet", "url": "https://example.com/x"})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_sheet_url"

    # Google trouble → short codes the screen translates.
    fake_g.fail_next = GoogleError(429, "RATE_LIMIT_EXCEEDED")
    r = c.post("/google/reports/export", json=RANGE)
    assert r.status_code == 429 and r.json()["detail"] == "google_rate_limited"


def test_export_needs_connection_feature_and_scope(client, fake_g):
    make_org("Plain", "o@plain.sa")
    c = login("o@plain.sa")
    r = c.post("/google/reports/export", json=RANGE)
    assert r.status_code == 409 and r.json()["detail"] == "google_not_connected"

    _, c2 = connected_org("Cal", "o@cal.sa", features=["calendar"])
    assert c2.post("/google/reports/export", json=RANGE).json()["detail"] == "google_feature_off"

    # Owner unticked "create files" at Google: import still works, export asks to reconnect.
    fake_g.granted_scope = "openid https://www.googleapis.com/auth/spreadsheets.readonly"
    make_org("Old", "o@old.sa")
    c3 = login("o@old.sa")
    connect(c3, ["sheets"])
    assert c3.get("/google/status").json()["features"] == ["sheets"]
    r = c3.post("/google/reports/export", json=RANGE)
    assert r.status_code == 409 and r.json()["detail"] == "google_reconnect_for_export"


def test_export_roles_and_company_isolation(client, fake_g, at):
    at(SUNDAY)
    org_id, c = connected_org(features=["sheets"])
    _calls(org_id)
    add_user(org_id, "viewer@acme.com", Role.viewer)
    v = login("viewer@acme.com")
    assert v.post("/google/reports/export", json=RANGE).status_code == 403
    assert v.get("/google/reports/export").status_code == 200

    other_id, o = connected_org("Other", "o@other.sa", features=["sheets"])
    res = o.post("/google/reports/export", json={**RANGE, "locale": "en"}).json()
    overview = {row[0]: row[1] for row in fake_g.sheets[res["spreadsheet_id"]]["tabs"]["Overview"][1:]}
    assert overview["Calls"] == 0  # the other company's calls never leak into this sheet
    with scoped(other_id) as db:
        from sqlalchemy import select

        assert len(db.execute(select(GoogleConnection)).scalars().all()) == 1
    assert c.get("/google/reports/export").json()["spreadsheet_id"] != res["spreadsheet_id"]
