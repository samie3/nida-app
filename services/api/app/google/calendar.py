"""Google Calendar as a calendar provider of the built-in calendar, plus the Google → Nida sync.

How it joins the rest of Nida (see docs/GOOGLE_SETUP.md → "For developers"):
  * There is ONE `meetings` table and ONE booking path: `app/booking/providers.py` (free slots,
    `book_meeting`, `cancel_meeting`, the AI's `/internal/agent-tools/*` tools, the `/calendar/*` screen).
  * This module registers `register_provider("google", factory)`. When a company connects Google with
    the Calendar feature, `calendar_settings.provider` becomes "google" (`use_google_calendar`); on
    disconnect it goes back to "builtin".
  * Google provider: busy = our booked meetings + Google free/busy; create_event writes the Google
    event (with a Meet link when switched on) and fills meet_url / html_link; cancel_event deletes it.
  * `sync_google` (every few minutes + "Sync now") brings changes made in Google back: moved or
    cancelled events update our meetings, events made in Google appear as busy meetings.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.booking.providers import (
    BookingError,
    BuiltinCalendar,
    CalendarProvider,
    get_calendar_settings,
    register_provider,
)
from app.google import oauth
from app.google.client import GoogleError, SyncTokenExpired, get_client
from app.models import Contact, ContactEvent, GoogleConnection, Meeting, Org

log = logging.getLogger("nida.google")
DEFAULTS = {"calendar_id": "primary", "add_meet": True}


def settings_of(conn: GoogleConnection | None) -> dict:
    return {**DEFAULTS, **((conn.calendar or {}) if conn else {})}


def _dt(v: dict, tz: ZoneInfo) -> datetime:
    if v.get("dateTime"):
        return datetime.fromisoformat(v["dateTime"].replace("Z", "+00:00"))
    return datetime.combine(date.fromisoformat(v["date"]), time(0), tz)  # all-day event


def _meet_link(ev: dict) -> str | None:
    if ev.get("hangoutLink"):
        return ev["hangoutLink"]
    for ep in (ev.get("conferenceData") or {}).get("entryPoints", []):
        if ep.get("entryPointType") == "video":
            return ep.get("uri")
    return None


def calendar_ready(conn: GoogleConnection | None) -> bool:
    return bool(conn and conn.status == "connected" and "calendar" in (conn.features or []))


class GoogleCalendarProvider(BuiltinCalendar):
    """Meetings stay in our table (busy times include them) and are mirrored to Google Calendar."""

    name = "google"

    def __init__(self, db: Session, org: Org, conn: GoogleConnection):
        super().__init__(db, org)
        self.conn = conn
        self.cfg = settings_of(conn)
        self.tz = ZoneInfo(org.timezone or "Asia/Riyadh")
        self.client = get_client()

    def _access(self) -> str:
        try:
            return oauth.require(self.db, "calendar")[1]
        except oauth.GoogleUnavailable as exc:
            raise BookingError(exc.code) from exc

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        out = super().busy(start, end)
        try:
            for b in self.client.freebusy(self._access(), self.cfg["calendar_id"], start, end):
                out.append((_dt({"dateTime": b["start"]}, self.tz), _dt({"dateTime": b["end"]}, self.tz)))
        except GoogleError as exc:
            log.warning("google freebusy failed: %s", exc.code)
            raise BookingError("calendar_unavailable") from exc
        return out

    def _times(self, meeting: Meeting) -> dict:
        return {
            "start": {
                "dateTime": meeting.starts_at.astimezone(self.tz).isoformat(),
                "timeZone": str(self.tz),
            },
            "end": {"dateTime": meeting.ends_at.astimezone(self.tz).isoformat(), "timeZone": str(self.tz)},
        }

    def create_event(self, meeting: Meeting) -> str | None:
        contact = self.db.get(Contact, meeting.contact_id) if meeting.contact_id else None
        body = {
            "summary": meeting.title,
            "description": meeting.notes,
            **self._times(meeting),
            "extendedProperties": {"private": {"nida_meeting_id": str(meeting.id)}},
            "reminders": {"useDefault": True},
        }
        if meeting.location:
            body["location"] = meeting.location
        if contact and contact.email:
            body["attendees"] = [{"email": contact.email}]
            meeting.attendees = [contact.email]
        meet = bool(self.cfg.get("add_meet", True))
        if meet:
            body["conferenceData"] = {
                "createRequest": {
                    "requestId": str(meeting.id),
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }
        try:
            ev = self.client.create_event(self._access(), self.cfg["calendar_id"], body, meet)
        except GoogleError as exc:
            log.warning("google create_event failed: %s", exc.code)
            raise BookingError("calendar_unavailable") from exc
        meeting.html_link = (ev.get("htmlLink") or "")[:1000]
        meeting.meet_url = (_meet_link(ev) or "")[:500]
        return ev.get("id")

    def move_event(self, meeting: Meeting) -> None:
        if meeting.provider != self.name or not meeting.external_id:
            return
        try:
            self.client.patch_event(
                self._access(), self.cfg["calendar_id"], meeting.external_id, self._times(meeting)
            )
        except GoogleError as exc:
            raise BookingError("calendar_unavailable") from exc

    def cancel_event(self, meeting: Meeting) -> None:
        if meeting.provider != self.name or not meeting.external_id:
            return
        try:
            self.client.delete_event(self._access(), self.cfg["calendar_id"], meeting.external_id)
        except GoogleError as exc:
            raise BookingError("calendar_unavailable") from exc


def _factory(db: Session, org: Org) -> CalendarProvider:
    conn = oauth.get_connection(db)
    if calendar_ready(conn) or (conn is not None and conn.status == "error"):
        # status "error" = reconnect needed: bookings fail loudly instead of double-booking Google.
        return GoogleCalendarProvider(db, org, conn)
    return BuiltinCalendar(db, org)


register_provider("google", _factory)


def use_google_calendar(db: Session, conn: GoogleConnection | None) -> None:
    """Point the company's calendar at Google while Calendar is connected, else back to built-in."""
    s = get_calendar_settings(db)
    want = "google" if calendar_ready(conn) else "builtin"
    if s.provider in ("builtin", "google") and s.provider != want:
        s.provider = want
        db.flush()


# ------------------------------------------------------------------------------------------ sync
def sync_google(db: Session, org: Org) -> dict:
    """Two-way sync, Google → Nida half (Nida → Google happens on every book/move/cancel):
    moved / cancelled events update our meetings; events made in Google appear as busy meetings."""
    conn, access = oauth.require(db, "calendar")
    cfg = settings_of(conn)
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    client = get_client()
    token = cfg.get("sync_token")
    stats = {"created": 0, "updated": 0, "canceled": 0}
    try:
        items, next_token = client.list_events(
            access, cfg["calendar_id"], token, None if token else clock.now() - timedelta(days=7)
        )
    except SyncTokenExpired:
        items, next_token = client.list_events(
            access, cfg["calendar_id"], None, clock.now() - timedelta(days=7)
        )
    for ev in items:
        _apply_event(db, ev, tz, stats)
    new_cfg = dict(conn.calendar or {})
    new_cfg.update(
        {"sync_token": next_token, "last_sync_at": clock.now().isoformat(), "last_sync_error": None}
    )
    conn.calendar = new_cfg
    db.flush()
    return stats


def _apply_event(db: Session, ev: dict, tz: ZoneInfo, stats: dict) -> None:
    eid = ev.get("id")
    if not eid:
        return
    nida_id = ((ev.get("extendedProperties") or {}).get("private") or {}).get("nida_meeting_id")
    meeting = None
    if nida_id:
        try:
            meeting = db.get(Meeting, uuid.UUID(nida_id))
        except ValueError:
            meeting = None
    if meeting is None:
        meeting = db.execute(
            select(Meeting).where(Meeting.provider == "google", Meeting.external_id == eid)
        ).scalar_one_or_none()
    canceled = ev.get("status") == "cancelled"  # Google's spelling
    if meeting is None:
        if canceled or not ev.get("start"):
            return
        db.add(
            Meeting(
                title=(ev.get("summary") or "")[:300],
                notes=(ev.get("description") or "")[:5000],
                location=(ev.get("location") or "")[:300],
                starts_at=_dt(ev["start"], tz),
                ends_at=_dt(ev["end"], tz),
                status="booked",
                booked_by="google",
                provider="google",
                external_id=eid,
                meet_url=(_meet_link(ev) or "")[:500],
                html_link=(ev.get("htmlLink") or "")[:1000],
                attendees=[a.get("email") for a in ev.get("attendees", []) if a.get("email")][:50],
                confirmation={},
            )
        )
        stats["created"] += 1
        return
    if canceled:
        if meeting.status == "booked":
            meeting.status = "canceled"
            stats["canceled"] += 1
            if meeting.contact_id:
                db.add(
                    ContactEvent(
                        contact_id=meeting.contact_id,
                        kind="meeting_canceled",
                        title=meeting.title,
                        meta={"meeting_id": str(meeting.id), "by": "google"},
                    )
                )
        return
    if ev.get("start") and ev.get("end"):
        s, e = _dt(ev["start"], tz), _dt(ev["end"], tz)
        if s != meeting.starts_at or e != meeting.ends_at or (ev.get("summary") or "") != meeting.title:
            meeting.starts_at, meeting.ends_at = s, e
            meeting.title = (ev.get("summary") or meeting.title)[:300]
            stats["updated"] += 1
    link = _meet_link(ev)
    if link and not meeting.meet_url:
        meeting.meet_url = link[:500]


def record_sync_error(conn: GoogleConnection, exc: Exception) -> None:
    cfg = dict(conn.calendar or {})
    cfg["last_sync_error"] = getattr(exc, "code", type(exc).__name__)
    cfg["last_sync_at"] = clock.now().isoformat()
    conn.calendar = cfg


__all__ = [
    "DEFAULTS",
    "GoogleCalendarProvider",
    "calendar_ready",
    "record_sync_error",
    "settings_of",
    "sync_google",
    "use_google_calendar",
]
