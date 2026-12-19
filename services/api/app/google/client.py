"""Thin Google REST client (httpx) + an in-memory fake with the same methods for tests and demos.

Only the handful of endpoints Nida needs are wrapped. Every method takes an access token; getting and
refreshing tokens is `app/google/oauth.py`'s job. Choose the implementation with GOOGLE_CLIENT
(`http` = real Google, `fake` = `FakeGoogle` below).
"""

from __future__ import annotations

import base64
import itertools
import os
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from app.config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - public endpoint, not a secret
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CAL = "https://www.googleapis.com/calendar/v3"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
PEOPLE = "https://people.googleapis.com/v1"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"


class GoogleError(Exception):
    """Any error answer from Google. `status` is the HTTP status (0 = network problem)."""

    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(f"{status} {code}: {message}"[:500])
        self.status = status
        self.code = code
        self.message = message[:500]


class GoogleAuthError(GoogleError):
    """The token was refused (revoked, expired refresh token, scope removed) → owner must reconnect."""


class SyncTokenExpired(GoogleError):
    """Calendar sync token too old (HTTP 410): do a full sync again."""


@dataclass
class Tokens:
    access_token: str
    expires_in: int
    refresh_token: str | None = None
    scope: str = ""


class GoogleClient(Protocol):
    def exchange_code(self, client_id: str, client_secret: str, code: str, redirect_uri: str) -> Tokens: ...
    def refresh(self, client_id: str, client_secret: str, refresh_token: str) -> Tokens: ...
    def revoke(self, token: str) -> None: ...
    def userinfo(self, access: str) -> dict: ...
    # Calendar
    def freebusy(self, access: str, calendar_id: str, start: datetime, end: datetime) -> list[dict]: ...
    def create_event(self, access: str, calendar_id: str, body: dict, meet: bool) -> dict: ...
    def patch_event(self, access: str, calendar_id: str, event_id: str, body: dict) -> dict: ...
    def delete_event(self, access: str, calendar_id: str, event_id: str) -> None: ...
    def list_events(
        self, access: str, calendar_id: str, sync_token: str | None, time_min: datetime | None
    ) -> tuple[list[dict], str | None]: ...
    # Gmail
    def send_message(self, access: str, raw: bytes, thread_id: str | None = None) -> dict: ...
    def list_messages(self, access: str, query: str, limit: int = 50) -> list[str]: ...
    def get_message(self, access: str, message_id: str) -> dict: ...
    # Contacts
    def list_connections(self, access: str, limit: int = 5000) -> list[dict]: ...
    # Sheets
    def spreadsheet_meta(self, access: str, spreadsheet_id: str) -> dict: ...
    def sheet_values(self, access: str, spreadsheet_id: str, sheet_name: str) -> list[list[str]]: ...
    def create_spreadsheet(self, access: str, title: str, tabs: list[str], rtl: bool = False) -> dict: ...
    def write_tab(
        self, access: str, spreadsheet_id: str, tab: str, rows: list[list], rtl: bool = False
    ) -> int: ...
    # Drive
    def ensure_folder(self, access: str, name: str, parent_id: str | None, folder_id: str | None) -> str: ...
    def upload_file(self, access: str, name: str, parent_id: str, path: str, mime: str) -> dict: ...
    def list_files(self, access: str, parent_id: str) -> list[dict]: ...
    def delete_file(self, access: str, file_id: str) -> None: ...


def _rfc3339(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------------------------- real
class HttpGoogle:
    """Real Google over HTTPS. Network errors become GoogleError(0, "network")."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=get_settings().google_timeout_seconds, transport=self._transport)

    def _req(self, method: str, url: str, access: str | None = None, **kw) -> httpx.Response:
        headers = kw.pop("headers", {}) or {}
        if access:
            headers["Authorization"] = f"Bearer {access}"
        try:
            with self._client() as c:
                r = c.request(method, url, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise GoogleError(0, "network", type(exc).__name__) from exc
        if r.status_code >= 400:
            raise _error_from(r)
        return r

    def _json(self, method: str, url: str, access: str | None = None, **kw) -> dict:
        r = self._req(method, url, access, **kw)
        return r.json() if r.content else {}

    # --- OAuth
    def _token(self, data: dict) -> Tokens:
        d = self._json("POST", TOKEN_URL, data=data)
        return Tokens(
            access_token=d["access_token"],
            expires_in=int(d.get("expires_in", 3600)),
            refresh_token=d.get("refresh_token"),
            scope=d.get("scope", ""),
        )

    def exchange_code(self, client_id, client_secret, code, redirect_uri) -> Tokens:
        return self._token(
            {
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
        )

    def refresh(self, client_id, client_secret, refresh_token) -> Tokens:
        return self._token(
            {
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
            }
        )

    def revoke(self, token: str) -> None:
        try:
            self._req("POST", REVOKE_URL, data={"token": token})
        except GoogleError:
            pass  # already revoked / expired: nothing left to do

    def userinfo(self, access: str) -> dict:
        return self._json("GET", USERINFO_URL, access)

    # --- Calendar
    def freebusy(self, access, calendar_id, start, end) -> list[dict]:
        d = self._json(
            "POST",
            f"{CAL}/freeBusy",
            access,
            json={"timeMin": _rfc3339(start), "timeMax": _rfc3339(end), "items": [{"id": calendar_id}]},
        )
        cal = (d.get("calendars") or {}).get(calendar_id) or {}
        if cal.get("errors"):
            raise GoogleError(400, cal["errors"][0].get("reason", "calendar_error"))
        return cal.get("busy", [])

    def create_event(self, access, calendar_id, body, meet) -> dict:
        params = {"sendUpdates": "all"}
        if meet:
            params["conferenceDataVersion"] = "1"
        return self._json(
            "POST", f"{CAL}/calendars/{quote(calendar_id, safe='')}/events", access, params=params, json=body
        )

    def patch_event(self, access, calendar_id, event_id, body) -> dict:
        return self._json(
            "PATCH",
            f"{CAL}/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}",
            access,
            params={"sendUpdates": "all"},
            json=body,
        )

    def delete_event(self, access, calendar_id, event_id) -> None:
        try:
            self._req(
                "DELETE",
                f"{CAL}/calendars/{quote(calendar_id, safe='')}/events/{quote(event_id, safe='')}",
                access,
                params={"sendUpdates": "all"},
            )
        except GoogleError as exc:
            if exc.status not in (404, 410):  # already gone = fine
                raise

    def list_events(self, access, calendar_id, sync_token, time_min) -> tuple[list[dict], str | None]:
        items: list[dict] = []
        params: dict[str, str] = {"maxResults": "250", "singleEvents": "true", "showDeleted": "true"}
        if sync_token:
            params["syncToken"] = sync_token
        elif time_min:
            params["timeMin"] = _rfc3339(time_min)
        url = f"{CAL}/calendars/{quote(calendar_id, safe='')}/events"
        for _ in range(40):  # 10,000 events max per sync
            try:
                d = self._json("GET", url, access, params=params)
            except GoogleError as exc:
                if exc.status == 410:
                    raise SyncTokenExpired(410, "sync_token_expired") from exc
                raise
            items += d.get("items", [])
            if d.get("nextPageToken"):
                params["pageToken"] = d["nextPageToken"]
                continue
            return items, d.get("nextSyncToken")
        return items, None

    # --- Gmail
    def send_message(self, access, raw, thread_id=None) -> dict:
        body: dict[str, Any] = {"raw": base64.urlsafe_b64encode(raw).decode()}
        if thread_id:
            body["threadId"] = thread_id
        return self._json("POST", f"{GMAIL}/messages/send", access, json=body)

    def list_messages(self, access, query, limit=50) -> list[str]:
        d = self._json("GET", f"{GMAIL}/messages", access, params={"q": query, "maxResults": str(limit)})
        return [m["id"] for m in d.get("messages", [])]

    def get_message(self, access, message_id) -> dict:
        return self._json(
            "GET", f"{GMAIL}/messages/{quote(message_id, safe='')}", access, params={"format": "full"}
        )

    # --- Contacts (People API)
    def list_connections(self, access, limit=5000) -> list[dict]:
        out: list[dict] = []
        params = {
            "personFields": "names,emailAddresses,phoneNumbers,organizations,biographies,addresses",
            "pageSize": "1000",
        }
        while len(out) < limit:
            d = self._json("GET", f"{PEOPLE}/people/me/connections", access, params=params)
            out += d.get("connections", [])
            if not d.get("nextPageToken"):
                break
            params["pageToken"] = d["nextPageToken"]
        return out[:limit]

    # --- Sheets
    def spreadsheet_meta(self, access, spreadsheet_id) -> dict:
        d = self._json(
            "GET",
            f"{SHEETS}/{quote(spreadsheet_id, safe='')}",
            access,
            params={"fields": "properties.title,sheets.properties.title"},
        )
        return {
            "title": (d.get("properties") or {}).get("title", ""),
            "sheets": [s["properties"]["title"] for s in d.get("sheets", [])],
        }

    def sheet_values(self, access, spreadsheet_id, sheet_name) -> list[list[str]]:
        rng = f"'{sheet_name.replace(chr(39), chr(39) * 2)}'" if sheet_name else "A:ZZ"
        d = self._json(
            "GET",
            f"{SHEETS}/{quote(spreadsheet_id, safe='')}/values/{quote(rng, safe='')}",
            access,
            params={"valueRenderOption": "FORMATTED_VALUE", "majorDimension": "ROWS"},
        )
        return [[str(c) for c in row] for row in d.get("values", [])]

    def create_spreadsheet(self, access, title, tabs, rtl=False) -> dict:
        """A new spreadsheet (owned by the signed-in Google account; drive.file scope is enough)."""
        d = self._json(
            "POST",
            SHEETS,
            access,
            json={
                "properties": {"title": title[:200]},
                "sheets": [{"properties": {"title": t, "rightToLeft": rtl}} for t in tabs],
            },
        )
        sid = d.get("spreadsheetId", "")
        return {
            "id": sid,
            "url": d.get("spreadsheetUrl") or f"https://docs.google.com/spreadsheets/d/{sid}/edit",
            "title": (d.get("properties") or {}).get("title", title),
        }

    def write_tab(self, access, spreadsheet_id, tab, rows, rtl=False) -> int:
        """Replace everything on one tab with `rows` (tab created when missing). RAW input: text that
        starts with "=" stays text, never a formula. Returns the number of rows written."""
        base = f"{SHEETS}/{quote(spreadsheet_id, safe='')}"
        if tab not in self.spreadsheet_meta(access, spreadsheet_id)["sheets"]:
            self._json(
                "POST",
                f"{base}:batchUpdate",
                access,
                json={"requests": [{"addSheet": {"properties": {"title": tab, "rightToLeft": rtl}}}]},
            )
        rng = quote(f"'{tab.replace(chr(39), chr(39) * 2)}'", safe="")
        self._json("POST", f"{base}/values/{rng}:clear", access, json={})
        self._json(
            "PUT",
            f"{base}/values/{rng}",
            access,
            params={"valueInputOption": "RAW"},
            json={"majorDimension": "ROWS", "values": rows},
        )
        return len(rows)

    # --- Drive
    def ensure_folder(self, access, name, parent_id, folder_id) -> str:
        if folder_id:
            try:
                d = self._json("GET", f"{DRIVE}/files/{folder_id}", access, params={"fields": "id,trashed"})
                if not d.get("trashed"):
                    return folder_id
            except GoogleError as exc:
                if exc.status != 404:
                    raise
        meta: dict[str, Any] = {"name": name, "mimeType": FOLDER_MIME}
        if parent_id:
            meta["parents"] = [parent_id]
        return self._json("POST", f"{DRIVE}/files", access, json=meta, params={"fields": "id"})["id"]

    def upload_file(self, access, name, parent_id, path, mime) -> dict:
        size = os.path.getsize(path)
        r = self._req(
            "POST",
            DRIVE_UPLOAD,
            access,
            params={"uploadType": "resumable", "fields": "id,name,size"},
            json={"name": name, "parents": [parent_id]},
            headers={"X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size)},
        )
        session_url = r.headers.get("location")
        if not session_url:
            raise GoogleError(500, "no_upload_session")
        with open(path, "rb") as fh:
            r2 = self._req(
                "PUT",
                session_url,
                access,
                content=fh,
                headers={"Content-Type": mime, "Content-Length": str(size)},
            )
        return r2.json()

    def list_files(self, access, parent_id) -> list[dict]:
        out: list[dict] = []
        params = {
            "q": f"'{parent_id}' in parents and trashed = false",
            "fields": "nextPageToken,files(id,name,createdTime,size,mimeType)",
            "pageSize": "1000",
        }
        for _ in range(50):
            d = self._json("GET", f"{DRIVE}/files", access, params=params)
            out += d.get("files", [])
            if not d.get("nextPageToken"):
                break
            params["pageToken"] = d["nextPageToken"]
        return out

    def delete_file(self, access, file_id) -> None:
        try:
            self._req("DELETE", f"{DRIVE}/files/{quote(file_id, safe='')}", access)
        except GoogleError as exc:
            if exc.status != 404:
                raise


def _error_from(r: httpx.Response) -> GoogleError:
    try:
        d = r.json()
    except ValueError:
        d = {}
    err = d.get("error")
    if isinstance(err, dict):  # API style: {"error": {"code": 403, "status": "PERMISSION_DENIED", ...}}
        code = str(err.get("status") or (err.get("errors") or [{}])[0].get("reason") or "error")
        message = str(err.get("message", ""))
    else:  # OAuth style: {"error": "invalid_grant", "error_description": "..."}
        code = str(err or "error")
        message = str(d.get("error_description", ""))
    if r.status_code == 401 or code in ("invalid_grant", "unauthorized_client", "UNAUTHENTICATED"):
        return GoogleAuthError(r.status_code, code, message)
    return GoogleError(r.status_code, code, message)


# --------------------------------------------------------------------------------------------- fake
@dataclass
class FakeGoogle:
    """In-memory Google used by tests (and `GOOGLE_CLIENT=fake` demos). Behaves like the real API
    for everything Nida uses: tokens, free/busy, events with Meet links + sync tokens, Gmail, People,
    Sheets and Drive. Tests can seed data (`inbox`, `people`, `sheets`, `events`) and inspect results."""

    valid_codes: set[str] = field(default_factory=lambda: {"good-code"})
    email: str = "owner@example.com"
    granted_scope: str | None = None  # None = grant exactly what was asked for
    events: dict[str, dict] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)  # event ids changed since each sync token
    sent: list[dict] = field(default_factory=list)
    inbox: dict[str, dict] = field(default_factory=dict)
    people: list[dict] = field(default_factory=list)
    sheets: dict[str, dict] = field(default_factory=dict)  # id -> {"title", "tabs": {name: rows}}
    # Sheets Nida may write to: with the drive.file scope only the ones Nida created itself.
    writable: set[str] = field(default_factory=set)
    files: dict[str, dict] = field(default_factory=dict)
    revoked: list[str] = field(default_factory=list)
    refresh_fails: bool = False
    fail_next: GoogleError | None = None
    calls: list[str] = field(default_factory=list)
    _ids: Any = field(default_factory=lambda: itertools.count(1))
    _lock: Any = field(default_factory=threading.Lock)

    def _id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"

    def _check(self, access: str, name: str) -> None:
        self.calls.append(name)
        if self.fail_next is not None:
            err, self.fail_next = self.fail_next, None
            raise err
        if not access.startswith("fake-access"):
            raise GoogleAuthError(401, "UNAUTHENTICATED", "bad token")

    # OAuth
    def exchange_code(self, client_id, client_secret, code, redirect_uri) -> Tokens:
        self.calls.append("exchange_code")
        if code not in self.valid_codes or not client_id or not client_secret:
            raise GoogleAuthError(400, "invalid_grant", "Bad code")
        return Tokens(
            access_token=self._id("fake-access-"),
            expires_in=3600,
            refresh_token=self._id("fake-refresh-"),
            scope=self.granted_scope or "",  # "" = everything that was asked for
        )

    def refresh(self, client_id, client_secret, refresh_token) -> Tokens:
        self.calls.append("refresh")
        if self.refresh_fails or refresh_token in self.revoked:
            raise GoogleAuthError(400, "invalid_grant", "Token has been expired or revoked.")
        return Tokens(access_token=self._id("fake-access-"), expires_in=3600)

    def revoke(self, token: str) -> None:
        self.revoked.append(token)

    def userinfo(self, access) -> dict:
        self._check(access, "userinfo")
        return {"email": self.email, "email_verified": True}

    # Calendar
    def freebusy(self, access, calendar_id, start, end) -> list[dict]:
        self._check(access, "freebusy")
        busy = []
        for e in self.events.values():
            if e.get("status") == "cancelled":
                continue
            s = _parse_dt(e["start"]["dateTime"])
            en = _parse_dt(e["end"]["dateTime"])
            if s < end and en > start:
                busy.append({"start": _rfc3339(s), "end": _rfc3339(en)})
        return busy

    def create_event(self, access, calendar_id, body, meet) -> dict:
        self._check(access, "create_event")
        eid = self._id("evt")
        ev = {**body, "id": eid, "status": "confirmed", "htmlLink": f"https://calendar.google.com/e/{eid}"}
        if meet:
            ev["hangoutLink"] = f"https://meet.google.com/fak-{eid}"
            ev["conferenceData"] = {
                **(body.get("conferenceData") or {}),
                "entryPoints": [{"entryPointType": "video", "uri": ev["hangoutLink"]}],
            }
        self.events[eid] = ev
        self.changes.append(eid)
        return ev

    def patch_event(self, access, calendar_id, event_id, body) -> dict:
        self._check(access, "patch_event")
        if event_id not in self.events:
            raise GoogleError(404, "notFound")
        self.events[event_id] = {**self.events[event_id], **body}
        self.changes.append(event_id)
        return dict(self.events[event_id])

    def delete_event(self, access, calendar_id, event_id) -> None:
        self._check(access, "delete_event")
        if event_id in self.events:
            self.events[event_id]["status"] = "cancelled"
            self.changes.append(event_id)

    def list_events(self, access, calendar_id, sync_token, time_min) -> tuple[list[dict], str | None]:
        self._check(access, "list_events")
        if sync_token == "expired":  # noqa: S105 - test marker, not a secret
            raise SyncTokenExpired(410, "sync_token_expired")
        if sync_token:
            start = int(sync_token.split("-")[1])
            ids = list(dict.fromkeys(self.changes[start:]))
            items = [self.events[i] for i in ids if i in self.events]
        else:
            items = [e for e in self.events.values() if e.get("status") != "cancelled"]
        return [dict(e) for e in items], f"sync-{len(self.changes)}"

    # test helper: an event made directly in Google Calendar
    def add_google_event(self, summary: str, start: datetime, end: datetime, **extra) -> dict:
        eid = self._id("gevt")
        ev = {
            "id": eid,
            "status": "confirmed",
            "summary": summary,
            "start": {"dateTime": _rfc3339(start)},
            "end": {"dateTime": _rfc3339(end)},
            "htmlLink": f"https://calendar.google.com/e/{eid}",
            **extra,
        }
        self.events[eid] = ev
        self.changes.append(eid)
        return ev

    # Gmail
    def send_message(self, access, raw, thread_id=None) -> dict:
        self._check(access, "send_message")
        mid = self._id("msg")
        tid = thread_id or self._id("thr")
        self.sent.append({"id": mid, "threadId": tid, "raw": raw})
        return {"id": mid, "threadId": tid, "labelIds": ["SENT"]}

    def list_messages(self, access, query, limit=50) -> list[str]:
        self._check(access, "list_messages")
        return list(self.inbox)[-limit:]

    def get_message(self, access, message_id) -> dict:
        self._check(access, "get_message")
        if message_id not in self.inbox:
            raise GoogleError(404, "notFound")
        return self.inbox[message_id]

    def add_inbox(self, from_header: str, subject: str, body: str, thread_id: str | None = None) -> str:
        mid = self._id("in")
        self.inbox[mid] = {
            "id": mid,
            "threadId": thread_id or self._id("thr"),
            "snippet": body[:100],
            "internalDate": str(int(datetime.now(UTC).timestamp() * 1000)),
            "payload": {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "From", "value": from_header},
                    {"name": "To", "value": self.email},
                    {"name": "Subject", "value": subject},
                ],
                "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()},
            },
        }
        return mid

    # Contacts
    def list_connections(self, access, limit=5000) -> list[dict]:
        self._check(access, "list_connections")
        return self.people[:limit]

    # Sheets
    def spreadsheet_meta(self, access, spreadsheet_id) -> dict:
        self._check(access, "spreadsheet_meta")
        if spreadsheet_id not in self.sheets:
            raise GoogleError(404, "NOT_FOUND", "Requested entity was not found.")
        s = self.sheets[spreadsheet_id]
        return {"title": s["title"], "sheets": list(s["tabs"])}

    def sheet_values(self, access, spreadsheet_id, sheet_name) -> list[list[str]]:
        self._check(access, "sheet_values")
        if spreadsheet_id not in self.sheets:
            raise GoogleError(404, "NOT_FOUND")
        tabs = self.sheets[spreadsheet_id]["tabs"]
        name = sheet_name or next(iter(tabs))
        if name not in tabs:
            raise GoogleError(400, "INVALID_ARGUMENT", "Unable to parse range")
        return [list(r) for r in tabs[name]]

    # Drive
    def create_spreadsheet(self, access, title, tabs, rtl=False) -> dict:
        self._check(access, "create_spreadsheet")
        sid = f"fakeSheet{next(self._ids):04d}xxxxxxxxxxxxxxxx"
        self.sheets[sid] = {"title": title, "tabs": {t: [] for t in tabs}, "rtl": rtl}
        self.writable.add(sid)
        return {"id": sid, "url": f"https://docs.google.com/spreadsheets/d/{sid}/edit", "title": title}

    def write_tab(self, access, spreadsheet_id, tab, rows, rtl=False) -> int:
        self._check(access, "write_tab")
        if spreadsheet_id not in self.sheets:
            raise GoogleError(404, "NOT_FOUND", "Requested entity was not found.")
        if spreadsheet_id not in self.writable:
            raise GoogleError(403, "PERMISSION_DENIED", "The caller does not have permission")
        self.sheets[spreadsheet_id]["tabs"][tab] = [list(r) for r in rows]
        return len(rows)

    def ensure_folder(self, access, name, parent_id, folder_id) -> str:
        self._check(access, "ensure_folder")
        if folder_id and folder_id in self.files and not self.files[folder_id].get("trashed"):
            return folder_id
        fid = self._id("fold")
        self.files[fid] = {
            "id": fid,
            "name": name,
            "parent": parent_id,
            "mimeType": FOLDER_MIME,
            "createdTime": _rfc3339(datetime.now(UTC)),
        }
        return fid

    def upload_file(self, access, name, parent_id, path, mime) -> dict:
        self._check(access, "upload_file")
        with open(path, "rb") as fh:
            data = fh.read()
        fid = self._id("file")
        self.files[fid] = {
            "id": fid,
            "name": name,
            "parent": parent_id,
            "mimeType": mime,
            "data": data,
            "size": str(len(data)),
            "createdTime": _rfc3339(datetime.now(UTC)),
        }
        return {"id": fid, "name": name, "size": str(len(data))}

    def list_files(self, access, parent_id) -> list[dict]:
        self._check(access, "list_files")
        return [
            {k: v for k, v in f.items() if k != "data"}
            for f in self.files.values()
            if f.get("parent") == parent_id and not f.get("trashed")
        ]

    def delete_file(self, access, file_id) -> None:
        self._check(access, "delete_file")
        self.files.pop(file_id, None)


def _parse_dt(v: str) -> datetime:
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


_fake: FakeGoogle | None = None


def fake_google(reset: bool = False) -> FakeGoogle:
    global _fake
    if _fake is None or reset:
        _fake = FakeGoogle()
    return _fake


def get_client() -> GoogleClient:
    if get_settings().google_client == "fake":
        return fake_google()
    return HttpGoogle()
