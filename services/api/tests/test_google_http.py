"""The real Google client (HttpGoogle) against a mocked network: request shapes and error handling."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.google.client import (
    DRIVE_UPLOAD,
    TOKEN_URL,
    GoogleAuthError,
    GoogleError,
    HttpGoogle,
    SyncTokenExpired,
)


def client_with(handler):
    return HttpGoogle(transport=httpx.MockTransport(handler))


def test_token_exchange_and_invalid_grant():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = req.content.decode()
        if "bad" in seen["body"]:
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Bad Request"})
        return httpx.Response(
            200, json={"access_token": "a", "expires_in": 3599, "refresh_token": "r", "scope": "openid email"}
        )

    g = client_with(handler)
    t = g.exchange_code("cid", "sec", "code1", "https://app/api/google/oauth/callback")
    assert t.access_token == "a" and t.refresh_token == "r" and t.expires_in == 3599
    assert "grant_type=authorization_code" in seen["body"] and "redirect_uri=https" in seen["body"]
    with pytest.raises(GoogleAuthError):
        g.refresh("cid", "sec", "bad")


def test_api_errors_and_401_and_network():
    def handler(req: httpx.Request):
        if "freeBusy" in req.url.path:
            return httpx.Response(
                401, json={"error": {"code": 401, "status": "UNAUTHENTICATED", "message": "x"}}
            )
        if "spreadsheets" in req.url.path:
            return httpx.Response(
                403, json={"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "no"}}
            )
        raise httpx.ConnectError("down")

    g = client_with(handler)
    now = datetime(2026, 12, 14, tzinfo=UTC)
    with pytest.raises(GoogleAuthError):
        g.freebusy("tok", "primary", now, now)
    with pytest.raises(GoogleError) as e:
        g.spreadsheet_meta("tok", "sheet")
    assert e.value.status == 403 and e.value.code == "PERMISSION_DENIED"
    with pytest.raises(GoogleError) as e:
        g.userinfo("tok")
    assert e.value.status == 0 and e.value.code == "network"


def test_create_event_requests_meet_and_sends_invites():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"id": "e1", "hangoutLink": "https://meet.google.com/abc"})

    ev = client_with(handler).create_event("tok", "team@group.calendar.google.com", {"summary": "x"}, True)
    assert ev["id"] == "e1"
    assert "conferenceDataVersion=1" in seen["url"] and "sendUpdates=all" in seen["url"]
    assert "team%40group.calendar.google.com" in seen["url"] and seen["auth"] == "Bearer tok"


def test_list_events_paginates_and_detects_expired_sync_token():
    def handler(req: httpx.Request):
        q = dict(req.url.params)
        if q.get("syncToken") == "old":
            return httpx.Response(410, json={"error": {"code": 410, "status": "GONE"}})
        if q.get("pageToken") == "p2":
            return httpx.Response(200, json={"items": [{"id": "b"}], "nextSyncToken": "s2"})
        return httpx.Response(200, json={"items": [{"id": "a"}], "nextPageToken": "p2"})

    g = client_with(handler)
    items, token = g.list_events("tok", "primary", None, datetime(2026, 12, 1, tzinfo=UTC))
    assert [i["id"] for i in items] == ["a", "b"] and token == "s2"
    with pytest.raises(SyncTokenExpired):
        g.list_events("tok", "primary", "old", None)


def test_drive_resumable_upload(tmp_path):
    f = tmp_path / "b.zip"
    f.write_bytes(b"PK" + b"0" * 100)
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, str(req.url).split("?")[0], dict(req.headers)))
        if req.method == "POST":
            assert req.url.params["uploadType"] == "resumable"
            assert json.loads(req.content) == {"name": "b.zip", "parents": ["folder"]}
            return httpx.Response(200, headers={"location": "https://upload.example/session1"})
        assert req.content == f.read_bytes()
        return httpx.Response(200, json={"id": "f1", "name": "b.zip", "size": "102"})

    res = client_with(handler).upload_file("tok", "b.zip", "folder", str(f), "application/zip")
    assert res["id"] == "f1"
    assert calls[0][1] == DRIVE_UPLOAD and calls[1][1] == "https://upload.example/session1"
    assert calls[0][2]["x-upload-content-length"] == "102"


def test_gmail_send_is_base64url_and_sheet_range_quoted():
    seen = {}

    def handler(req: httpx.Request):
        seen.setdefault("urls", []).append(str(req.url))
        if req.url.path.endswith("/send"):
            seen["body"] = json.loads(req.content)
            return httpx.Response(200, json={"id": "m1", "threadId": "t1"})
        return httpx.Response(200, json={"values": [["a", 1]]})

    g = client_with(handler)
    assert g.send_message("tok", b"Subject: hi\r\n\r\nbody", "t0") == {"id": "m1", "threadId": "t1"}
    assert seen["body"]["threadId"] == "t0" and "+" not in seen["body"]["raw"]
    assert g.sheet_values("tok", "sid", "Menu's") == [["a", "1"]]
    assert "Menu%27%27s" in seen["urls"][-1]
    assert TOKEN_URL.startswith("https://oauth2.googleapis.com")


def test_create_spreadsheet_and_write_tab_request_shapes():
    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content) if req.content else None
        seen.append((req.method, req.url.raw_path.decode(), dict(req.url.params), body))
        if req.method == "POST" and req.url.path == "/v4/spreadsheets":
            return httpx.Response(200, json={"spreadsheetId": "S1", "spreadsheetUrl": "https://x/S1"})
        if req.method == "GET":
            return httpx.Response(
                200, json={"properties": {"title": "T"}, "sheets": [{"properties": {"title": "A"}}]}
            )
        return httpx.Response(200, json={})

    g = client_with(handler)
    made = g.create_spreadsheet("tok", "Report", ["A", "B"], rtl=True)
    assert made == {"id": "S1", "url": "https://x/S1", "title": "Report"}
    assert seen[0][3]["sheets"][1]["properties"] == {"title": "B", "rightToLeft": True}
    seen.clear()
    assert g.write_tab("tok", "S1", "B's tab", [["=1+1", 2]]) == 1
    methods = [(m, p.split("/v4/spreadsheets/")[1].split("?")[0]) for m, p, _, _ in seen]
    assert methods[0] == ("GET", "S1")
    assert methods[1] == ("POST", "S1:batchUpdate")  # tab missing → added
    assert seen[1][3]["requests"][0]["addSheet"]["properties"]["title"] == "B's tab"
    assert methods[2] == ("POST", "S1/values/%27B%27%27s%20tab%27:clear")
    assert methods[3][0] == "PUT" and seen[3][2] == {"valueInputOption": "RAW"}  # never formulas
    assert seen[3][3]["values"] == [["=1+1", 2]]
