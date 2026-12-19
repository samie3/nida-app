"""Built-in calendar: booking settings, free slots, meetings (book, reschedule, cancel)."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app import clock
from app.audit import audit
from app.booking.providers import (
    BookingError,
    available_providers,
    book_meeting,
    cancel_meeting,
    free_slots,
    get_calendar_settings,
    is_free,
    move_meeting,
)
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import Contact, Meeting

router = APIRouter(prefix="/calendar", tags=["calendar"])
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class CalendarSettingsIn(BaseModel):
    provider: str | None = None
    slot_minutes: int | None = Field(None, ge=10, le=240)
    buffer_minutes: int | None = Field(None, ge=0, le=120)
    day_start: str | None = Field(None, pattern=HHMM)
    day_end: str | None = Field(None, pattern=HHMM)
    days: list[int] | None = Field(None, max_length=7)
    min_notice_minutes: int | None = Field(None, ge=0, le=60 * 24 * 7)
    horizon_days: int | None = Field(None, ge=1, le=90)
    avoid_prayer: bool | None = None
    location: str | None = Field(None, max_length=300)
    confirm_channels: list[str] | None = Field(None, max_length=3)

    @field_validator("days")
    @classmethod
    def _days(cls, v):
        if v is not None and any(d not in range(7) for d in v):
            raise ValueError("invalid_days")
        return sorted(set(v)) if v is not None else v

    @field_validator("confirm_channels")
    @classmethod
    def _chans(cls, v):
        if v is not None and any(c not in ("whatsapp", "sms", "email") for c in v):
            raise ValueError("invalid_channel")
        return list(dict.fromkeys(v)) if v is not None else v


def _settings_out(ctx: TenantContext) -> dict:
    s = get_calendar_settings(ctx.db)
    return {
        "provider": s.provider,
        "providers": available_providers(),
        "slot_minutes": s.slot_minutes,
        "buffer_minutes": s.buffer_minutes,
        "day_start": s.day_start,
        "day_end": s.day_end,
        "days": s.days,
        "min_notice_minutes": s.min_notice_minutes,
        "horizon_days": s.horizon_days,
        "avoid_prayer": s.avoid_prayer,
        "location": s.location,
        "confirm_channels": s.confirm_channels,
        "timezone": ctx.org.timezone,
    }


@router.get("/settings")
def get_settings_(ctx: TenantContext = CanView) -> dict:
    out = _settings_out(ctx)
    ctx.db.commit()
    return out


@router.put("/settings")
def put_settings(body: CalendarSettingsIn, ctx: TenantContext = CanAdmin) -> dict:
    s = get_calendar_settings(ctx.db)
    data = body.model_dump(exclude_unset=True)
    if data.get("provider") and data["provider"] not in available_providers():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_not_available")
    start, end = data.get("day_start", s.day_start), data.get("day_end", s.day_end)
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_hours")
    for k, v in data.items():
        if v is not None:
            setattr(s, k, v)
    audit(ctx.db, ctx, "calendar_settings.updated", "calendar_settings", s.id, fields=sorted(data))
    ctx.db.commit()
    return _settings_out(ctx)


@router.get("/slots")
def slots(
    ctx: TenantContext = CanView,
    start: date | None = None,
    days: int = Query(7, ge=1, le=62),
    duration: int | None = Query(None, ge=10, le=240),
) -> dict:
    try:
        out = free_slots(ctx.db, ctx.org, start_day=start, days=days, duration=duration)
    except BookingError as exc:  # the calendar provider (e.g. Google) can't be reached
        ctx.db.commit()  # keep a refreshed token / reconnect flag
        raise HTTPException(status.HTTP_409_CONFLICT, exc.code) from exc
    ctx.db.commit()
    return {"slots": out, "timezone": ctx.org.timezone}


class MeetingOut(BaseModel):
    model_config = {"from_attributes": True}
    id: uuid.UUID
    contact_id: uuid.UUID | None
    title: str
    starts_at: datetime
    ends_at: datetime
    status: str
    location: str
    notes: str
    provider: str
    meet_url: str = ""
    html_link: str = ""
    attendees: list[str] = []
    booked_by: str
    call_id: uuid.UUID | None
    confirmation: dict
    created_at: datetime
    contact_name: str = ""
    contact_phone: str | None = None


def _out(ctx: TenantContext, meetings: list[Meeting]) -> list[MeetingOut]:
    ids = {m.contact_id for m in meetings if m.contact_id}
    contacts = (
        {c.id: c for c in ctx.db.execute(select(Contact).where(Contact.id.in_(ids))).scalars()} if ids else {}
    )
    out = []
    for m in meetings:
        row = MeetingOut.model_validate(m)
        c = contacts.get(m.contact_id)
        if c:
            row.contact_name, row.contact_phone = c.full_name, c.phone
        out.append(row)
    return out


@router.get("/meetings", response_model=list[MeetingOut])
def list_meetings(
    ctx: TenantContext = CanView,
    start: datetime | None = None,
    end: datetime | None = None,
    contact_id: uuid.UUID | None = None,
    include_canceled: bool = False,
):
    now = clock.now()
    start = start or now - timedelta(days=1)
    end = end or start + timedelta(days=31)
    q = (
        select(Meeting)
        .where(Meeting.starts_at < end, Meeting.ends_at > start)
        .order_by(Meeting.starts_at)
        .limit(500)
    )
    if contact_id:
        q = (
            select(Meeting)
            .where(Meeting.contact_id == contact_id)
            .order_by(Meeting.starts_at.desc())
            .limit(50)
        )
    if not include_canceled:
        q = q.where(Meeting.status != "canceled")
    return _out(ctx, list(ctx.db.execute(q).scalars()))


class MeetingIn(BaseModel):
    contact_id: uuid.UUID | None = None
    starts_at: datetime
    duration_minutes: int | None = Field(None, ge=10, le=480)
    title: str = Field("", max_length=300)
    notes: str = Field("", max_length=5000)
    confirm: bool = True
    # Team members may book outside the bookable hours (the AI never can).
    allow_outside_hours: bool = False


@router.post("/meetings", response_model=MeetingOut, status_code=201)
def create_meeting(body: MeetingIn, ctx: TenantContext = CanEdit):
    contact = None
    if body.contact_id:
        contact = ctx.db.get(Contact, body.contact_id)
        if contact is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    try:
        m = book_meeting(
            ctx.db,
            ctx.org,
            contact=contact,
            start=body.starts_at,
            duration=body.duration_minutes,
            title=body.title,
            notes=body.notes,
            booked_by="user",
            owner_user_id=ctx.user.id,
            confirm=body.confirm,
            enforce_hours=not body.allow_outside_hours,
        )
    except BookingError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.code) from exc
    audit(ctx.db, ctx, "meeting.booked", "meeting", m.id)
    ctx.db.commit()
    ctx.db.refresh(m)
    return _out(ctx, [m])[0]


class MeetingPatch(BaseModel):
    status: str | None = Field(None, pattern="^(booked|canceled|done|no_show)$")
    starts_at: datetime | None = None
    title: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=5000)


@router.patch("/meetings/{meeting_id}", response_model=MeetingOut)
def update_meeting(meeting_id: uuid.UUID, body: MeetingPatch, ctx: TenantContext = CanEdit):
    m = ctx.db.get(Meeting, meeting_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    try:
        if body.starts_at is not None and body.starts_at != m.starts_at:
            duration = int((m.ends_at - m.starts_at).total_seconds() // 60)
            old_status, m.status = m.status, "canceled"  # free its own slot while checking
            ctx.db.flush()
            ok = is_free(ctx.db, ctx.org, body.starts_at, duration)
            m.status = old_status
            if not ok:
                raise HTTPException(status.HTTP_409_CONFLICT, "slot_unavailable")
            move_meeting(ctx.db, ctx.org, m, body.starts_at)
        if body.status == "canceled":
            cancel_meeting(ctx.db, ctx.org, m)
        elif body.status:
            m.status = body.status
    except BookingError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.code) from exc
    if body.title is not None:
        m.title = body.title
    if body.notes is not None:
        m.notes = body.notes
    audit(ctx.db, ctx, "meeting.updated", "meeting", m.id, fields=sorted(body.model_fields_set))
    ctx.db.commit()
    ctx.db.refresh(m)
    return _out(ctx, [m])[0]


@router.delete("/meetings/{meeting_id}", status_code=204)
def delete_meeting(meeting_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    m = ctx.db.get(Meeting, meeting_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    try:
        cancel_meeting(ctx.db, ctx.org, m)
    except BookingError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.code) from exc
    ctx.db.delete(m)
    ctx.db.commit()
    return Response(status_code=204)
