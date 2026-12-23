"""Calendar providers and meeting booking.

`CalendarProvider` is the interface every calendar implements:
    busy(start, end) -> [(start, end)]       times that are taken
    create_event(meeting) -> external id      write the meeting
    move_event(meeting)                       the meeting got a new time
    cancel_event(meeting)                     remove it
The built-in provider stores meetings in our own `meetings` table. Google Calendar
(`app/google/calendar.py`) plugs in with `register_provider("google", factory)`; connecting Google
Calendar sets `calendar_settings.provider = "google"`. Every provider keeps the meeting row here too
(one `meetings` table); a provider may raise BookingError when its calendar can't be reached.

Free slots = working days/hours (calendar settings) - busy times - buffer - minimum notice - prayer
windows (Saudi prayer times, optional), within the booking horizon.
"""

import uuid
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.compliance.engine import Rules, parse_hhmm
from app.models import CalendarSettings, Contact, ContactEvent, Meeting, Org
from app.singleton import save_first


class CalendarProvider(Protocol):
    name: str

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]: ...

    def create_event(self, meeting: Meeting) -> str | None: ...

    def move_event(self, meeting: Meeting) -> None: ...

    def cancel_event(self, meeting: Meeting) -> None: ...


class BuiltinCalendar:
    """Meetings live in our database only."""

    name = "builtin"

    def __init__(self, db: Session, org: Org):
        self.db, self.org = db, org

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        rows = self.db.execute(
            select(Meeting.starts_at, Meeting.ends_at).where(
                Meeting.status == "booked", Meeting.starts_at < end, Meeting.ends_at > start
            )
        ).all()
        return [(s, e) for s, e in rows]

    def create_event(self, meeting: Meeting) -> str | None:  # noqa: ARG002 - the row is the event
        return None

    def move_event(self, meeting: Meeting) -> None:  # noqa: ARG002
        return None

    def cancel_event(self, meeting: Meeting) -> None:  # noqa: ARG002
        return None


_FACTORIES: dict[str, Callable[[Session, Org], CalendarProvider]] = {"builtin": BuiltinCalendar}


def register_provider(name: str, factory: Callable[[Session, Org], CalendarProvider]) -> None:
    _FACTORIES[name] = factory


def available_providers() -> list[str]:
    return sorted(_FACTORIES)


def get_calendar_settings(db: Session) -> CalendarSettings:
    row = db.execute(select(CalendarSettings)).scalar_one_or_none()
    if row is None:
        row = CalendarSettings()
        row = save_first(db, row)
    return row


def get_provider(db: Session, org: Org) -> CalendarProvider:
    s = get_calendar_settings(db)
    return _FACTORIES.get(s.provider, BuiltinCalendar)(db, org)


class BookingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --------------------------------------------------------------------------- free slots
def _overlaps(s: datetime, e: datetime, ranges: list[tuple[datetime, datetime]]) -> bool:
    return any(s < re and e > rs for rs, re in ranges)


def free_slots(
    db: Session,
    org: Org,
    *,
    start_day: date | None = None,
    days: int | None = None,
    duration: int | None = None,
    now: datetime | None = None,
    limit: int = 200,
) -> list[dict]:
    """Bookable slots (org-local times) from `start_day` for `days` days."""
    now = now or clock.now()
    s = get_calendar_settings(db)
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    duration = duration or s.slot_minutes
    local_now = now.astimezone(tz)
    first = max(start_day or local_now.date(), local_now.date())
    span = min(days or s.horizon_days, s.horizon_days, 62)
    last = local_now.date() + timedelta(days=s.horizon_days)
    window_start = datetime.combine(first, time(0), tz)
    window_end = datetime.combine(min(first + timedelta(days=span), last + timedelta(days=1)), time(0), tz)
    provider = get_provider(db, org)
    buffer = timedelta(minutes=s.buffer_minutes)
    busy = [(a - buffer, b + buffer) for a, b in provider.busy(window_start, window_end)]
    rules = Rules.load(db, org) if s.avoid_prayer else None
    earliest = now + timedelta(minutes=s.min_notice_minutes)
    step = timedelta(minutes=max(15, min(duration, 60)))
    out: list[dict] = []
    d = first
    while d < window_end.date() and d <= last and len(out) < limit:
        if d.weekday() in set(s.days or []):
            prayer = [(ws, we) for _, ws, we in rules.prayer_windows(d)] if rules else []
            cur = datetime.combine(d, parse_hhmm(s.day_start), tz)
            day_end = datetime.combine(d, parse_hhmm(s.day_end), tz)
            while cur + timedelta(minutes=duration) <= day_end and len(out) < limit:
                end = cur + timedelta(minutes=duration)
                if cur >= earliest and not _overlaps(cur, end, busy) and not _overlaps(cur, end, prayer):
                    out.append({"start": cur.isoformat(), "end": end.isoformat()})
                cur += step
        d += timedelta(days=1)
    return out


def is_free(db: Session, org: Org, start: datetime, duration: int, now: datetime | None = None) -> bool:
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    local = start.astimezone(tz)
    for slot in free_slots(db, org, start_day=local.date(), days=1, duration=duration, now=now, limit=500):
        if datetime.fromisoformat(slot["start"]) == local:
            return True
    return False


# --------------------------------------------------------------------------- booking
def book_meeting(
    db: Session,
    org: Org,
    *,
    contact: Contact | None,
    start: datetime,
    duration: int | None = None,
    title: str = "",
    notes: str = "",
    booked_by: str = "user",
    call_id: uuid.UUID | None = None,
    owner_user_id: uuid.UUID | None = None,
    confirm: bool = True,
    enforce_hours: bool = True,
    now: datetime | None = None,
) -> Meeting:
    now = now or clock.now()
    s = get_calendar_settings(db)
    duration = duration or s.slot_minutes
    if start.tzinfo is None:
        start = start.replace(tzinfo=ZoneInfo(org.timezone or "Asia/Riyadh"))
    if start < now:
        raise BookingError("slot_in_past")
    end = start + timedelta(minutes=duration)
    if enforce_hours:
        if not is_free(db, org, start, duration, now=now):
            raise BookingError("slot_unavailable")
    elif get_provider(db, org).busy(start, end):
        raise BookingError("slot_unavailable")
    provider = get_provider(db, org)
    who = (contact.full_name or contact.phone or contact.email) if contact else ""
    meeting = Meeting(
        contact_id=contact.id if contact else None,
        title=(title or (f"{org.name} – {who}" if who else org.name))[:300],
        starts_at=start,
        ends_at=end,
        status="booked",
        location=s.location,
        notes=notes[:5000],
        provider=provider.name,
        booked_by=booked_by,
        call_id=call_id,
        owner_user_id=owner_user_id,
        confirmation={},
        attendees=[],
    )
    db.add(meeting)
    db.flush()
    meeting.external_id = provider.create_event(meeting)
    if contact is not None:
        db.add(
            ContactEvent(
                contact_id=contact.id,
                kind="meeting",
                title=meeting.title,
                body=meeting.meet_url,
                meta={"meeting_id": str(meeting.id), "starts_at": start.isoformat(), "by": booked_by},
            )
        )
    if confirm and contact is not None:
        send_confirmation(db, org, meeting, contact, now)
    from app.automations.engine import emit

    emit(
        db,
        org,
        "meeting_booked",
        contact.id if contact else None,
        {"meeting_id": str(meeting.id), "starts_at": start.isoformat()},
        dedupe=f"meeting:{meeting.id}",
        now=now,
    )
    db.flush()
    return meeting


CONFIRM = {
    "ar": "تم تأكيد موعدك مع {company} يوم {day} الساعة {time}.{where} نتطلع للقائك.",
    "en": "Your appointment with {company} is confirmed for {day} at {time}.{where} See you then.",
}
WEEKDAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def confirmation_text(org: Org, meeting: Meeting) -> str:
    lang = "en" if (org.locale or "ar") == "en" else "ar"
    local = meeting.starts_at.astimezone(ZoneInfo(org.timezone or "Asia/Riyadh"))
    if lang == "ar":
        day = f"{WEEKDAYS_AR[local.weekday()]} {local:%d/%m/%Y}"
        hour = local.hour % 12 or 12
        tm = f"{hour}:{local:%M} {'صباحًا' if local.hour < 12 else 'مساءً'}"
        where = f" المكان: {meeting.location}." if meeting.location else ""
    else:
        day = f"{local:%A %d %b %Y}"
        tm = f"{local:%I:%M %p}".lstrip("0")
        where = f" Location: {meeting.location}." if meeting.location else ""
    return CONFIRM[lang].format(company=org.name, day=day, time=tm, where=where)


def send_confirmation(db: Session, org: Org, meeting: Meeting, contact: Contact, now: datetime) -> None:
    """First channel that goes through wins (order from calendar settings)."""
    from app.messaging.service import SendRequest, send

    s = get_calendar_settings(db)
    text = confirmation_text(org, meeting)
    tried = []
    for channel in s.confirm_channels or []:
        msg = send(
            db,
            org,
            SendRequest(
                channel=channel,
                contact=contact,
                body=text,
                subject=meeting.title if channel == "email" else "",
                purpose="service",
                sent_by="system",
            ),
            now,
        )
        tried.append({"channel": channel, "status": msg.status, "error": msg.error})
        if msg.status == "sent":
            meeting.confirmation = {"channel": channel, "message_id": str(msg.id), "tried": tried}
            return
    meeting.confirmation = {"channel": None, "tried": tried}


def cancel_meeting(db: Session, org: Org, meeting: Meeting) -> None:
    if meeting.status == "canceled":
        return
    get_provider(db, org).cancel_event(meeting)
    meeting.status = "canceled"
    if meeting.contact_id:
        db.add(ContactEvent(contact_id=meeting.contact_id, kind="meeting_canceled", title=meeting.title))


def move_meeting(db: Session, org: Org, meeting: Meeting, start: datetime) -> None:
    """New time for a booked meeting (checked against free slots by the caller)."""
    duration = meeting.ends_at - meeting.starts_at
    meeting.starts_at, meeting.ends_at = start, start + duration
    get_provider(db, org).move_event(meeting)
