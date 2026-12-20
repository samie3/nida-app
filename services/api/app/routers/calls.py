"""Calls: live board, history, one call (transcript, summary, recording), Stop All, callbacks."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from app import clock
from app.audit import audit
from app.calls import recordings
from app.calls.dialer import local_day_start, org_status
from app.calls.dispatch import DispatchError, get_dispatcher, safe
from app.calls.lifecycle import finish_call
from app.compliance.engine import Rules, agent_flags, check_time, get_settings, next_allowed, on_dnc
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import (
    ACTIVE_CALL_STATUSES,
    BusinessProfile,
    Call,
    Callback,
    Campaign,
    Contact,
    SimLine,
)
from app.privacy import mask_call_rows
from app.schemas import ORM, clean
from app.services.phone import normalize_phone, org_region

router = APIRouter(tags=["calls"])


class CallRow(ORM):
    id: uuid.UUID
    direction: str
    status: str
    contact_id: uuid.UUID | None
    campaign_id: uuid.UUID | None
    line_id: uuid.UUID | None
    remote_number: str
    created_at: datetime
    started_at: datetime | None
    answered_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int
    end_reason: str | None
    hangup_by: str | None
    outcome: str | None
    sentiment: str | None
    summary: str
    ai_status: str
    has_recording: bool = False
    contact_name: str | None = None
    campaign_name: str | None = None
    line_name: str | None = None


class CallDetail(CallRow):
    transcript: list
    next_step: str
    transferred_to: str | None
    ai_error: str | None
    flags: dict
    recording_channels: int = 0  # 1 = both voices mixed, 2 = stereo (customer left, AI right)


class CallPage(BaseModel):
    items: list[CallRow]
    total: int


def _rows(ctx: TenantContext, calls: list[Call], model=CallRow) -> list:
    contact_ids = {c.contact_id for c in calls if c.contact_id}
    camp_ids = {c.campaign_id for c in calls if c.campaign_id}
    line_ids = {c.line_id for c in calls if c.line_id}
    names = (
        dict(ctx.db.execute(select(Contact.id, Contact.full_name).where(Contact.id.in_(contact_ids))).all())
        if contact_ids
        else {}
    )
    camps = (
        dict(ctx.db.execute(select(Campaign.id, Campaign.name).where(Campaign.id.in_(camp_ids))).all())
        if camp_ids
        else {}
    )
    lines = (
        dict(ctx.db.execute(select(SimLine.id, SimLine.name).where(SimLine.id.in_(line_ids))).all())
        if line_ids
        else {}
    )
    out = []
    for c in calls:
        row = model.model_validate(c)
        row.has_recording = bool(c.recording_path)
        row.contact_name = names.get(c.contact_id)
        row.campaign_name = camps.get(c.campaign_id)
        row.line_name = lines.get(c.line_id)
        out.append(row)
    return mask_call_rows(ctx, out)  # sensitive mode (5.12)


def _get(ctx: TenantContext, call_id: uuid.UUID) -> Call:
    call = ctx.db.get(Call, call_id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return call


@router.get("/calls", response_model=CallPage)
def list_calls(
    ctx: TenantContext = CanView,
    campaign_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    direction: Literal["in", "out"] | None = None,
    outcome: str | None = Query(None, max_length=32),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
):
    stmt = select(Call)
    if campaign_id:
        stmt = stmt.where(Call.campaign_id == campaign_id)
    if contact_id:
        stmt = stmt.where(Call.contact_id == contact_id)
    if direction:
        stmt = stmt.where(Call.direction == direction)
    if outcome:
        stmt = stmt.where(Call.outcome == outcome)
    total = ctx.db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    calls = ctx.db.execute(
        stmt.order_by(Call.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return CallPage(items=_rows(ctx, list(calls)), total=total)


@router.get("/calls/live")
def live(ctx: TenantContext = CanView) -> dict:
    """Live call board: active calls, lines, today's counters and whether calling is allowed now."""
    now = clock.now()
    calls = list(
        ctx.db.execute(
            select(Call).where(Call.status.in_(ACTIVE_CALL_STATUSES)).order_by(Call.created_at)
        ).scalars()
    )
    day = local_day_start(ctx.org, now)
    total, answered = ctx.db.execute(
        select(func.count(), func.count(Call.answered_at)).where(Call.created_at >= day)
    ).one()
    callbacks_due = ctx.db.execute(
        select(func.count()).where(Callback.status == "pending", Callback.due_at <= now)
    ).scalar_one()
    running = ctx.db.execute(select(func.count()).where(Campaign.status == "running")).scalar_one()
    st = org_status(ctx.db, ctx.org, now)
    ctx.db.commit()
    return {
        "calls": [r.model_dump(mode="json") for r in _rows(ctx, calls)],
        "today": {"calls": total, "answered": answered},
        "callbacks_due": callbacks_due,
        "running_campaigns": running,
        "status": {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in st.items()},
    }


@router.get("/calls/{call_id}", response_model=CallDetail)
def get_call(call_id: uuid.UUID, ctx: TenantContext = CanView):
    call = _get(ctx, call_id)
    row = _rows(ctx, [call], CallDetail)[0]
    row.recording_channels = recordings.channels(ctx.org_id, call.recording_path) if row.has_recording else 0
    return row


@router.get("/calls/{call_id}/recording")
def get_recording(call_id: uuid.UUID, ctx: TenantContext = CanView):
    call = _get(ctx, call_id)
    path = recordings.path_for(ctx.org_id, call.recording_path) if call.recording_path else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no_recording")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})


@router.post("/calls/{call_id}/hangup", response_model=CallDetail)
def hangup(call_id: uuid.UUID, ctx: TenantContext = CanEdit):
    call = _get(ctx, call_id)
    if call.status in ACTIVE_CALL_STATUSES:
        safe(get_dispatcher().hangup, str(call.id), "manual")
        finish_call(ctx.db, call, status="canceled", end_reason="manual", hangup_by="system", now=clock.now())
        audit(ctx.db, ctx, "call.hangup", "call", call.id)
        ctx.db.commit()
    return _rows(ctx, [call], CallDetail)[0]


# ---------------- Stop All ----------------
@router.post("/calls/stop-all")
def stop_all(ctx: TenantContext = CanEdit) -> dict:
    """The big red button: pause the org, pause every running campaign, end every live call."""
    now = clock.now()
    s = get_settings(ctx.db)
    s.calls_paused, s.paused_at, s.paused_by = True, now, ctx.user.email
    paused = ctx.db.execute(
        update(Campaign).where(Campaign.status == "running").values(status="paused", paused_reason="stop_all")
    ).rowcount
    active = list(ctx.db.execute(select(Call).where(Call.status.in_(ACTIVE_CALL_STATUSES))).scalars())
    ctx.db.commit()  # the switch is saved first, so the dialer stops even if hang-ups below are slow
    dispatcher = get_dispatcher()
    safe(dispatcher.stop_all, str(ctx.org_id))
    for call in active:
        safe(dispatcher.hangup, str(call.id), "stop_all")
        finish_call(ctx.db, call, status="canceled", end_reason="stop_all", hangup_by="system", now=now)
    audit(ctx.db, ctx, "calls.stop_all", "org", ctx.org_id, campaigns=paused, calls=len(active))
    ctx.db.commit()
    return {"paused": True, "campaigns_paused": paused, "calls_ended": len(active)}


@router.post("/calls/resume")
def resume(ctx: TenantContext = CanAdmin) -> dict:
    """Allow calling again. Campaigns stay paused until someone starts each one on purpose."""
    s = get_settings(ctx.db)
    s.calls_paused, s.paused_at, s.paused_by = False, None, None
    audit(ctx.db, ctx, "calls.resume", "org", ctx.org_id)
    ctx.db.commit()
    return {"paused": False}


@router.get("/calls-status")
def calls_status(ctx: TenantContext = CanView) -> dict:
    st = org_status(ctx.db, ctx.org, clock.now())
    ctx.db.commit()
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in st.items()}


class TestCallIn(BaseModel):
    line_id: uuid.UUID
    to: str = Field(min_length=3, max_length=40)


@router.post("/calls/test", response_model=CallDetail, status_code=201)
def test_call(body: TestCallIn, ctx: TenantContext = CanAdmin):
    """Owner's hardware test: one call from a chosen line to a number (all compliance rules still apply)."""
    now = clock.now()
    to = normalize_phone(body.to, org_region(ctx.db))
    if not to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_phone")
    line = ctx.db.get(SimLine, body.line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if on_dnc(ctx.db, to):
        raise HTTPException(status.HTTP_409_CONFLICT, "dnc")
    gate = check_time(Rules.load(ctx.db, ctx.org), now)
    if not gate.allowed:
        raise HTTPException(status.HTTP_409_CONFLICT, gate.reason)
    if ctx.db.execute(
        select(Call.id).where(Call.line_id == line.id, Call.status.in_(ACTIVE_CALL_STATUSES))
    ).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "line_busy")
    contact = ctx.db.execute(select(Contact).where(Contact.phone == to)).scalar_one_or_none()
    profile = ctx.db.execute(select(BusinessProfile)).scalar_one_or_none()
    call = Call(
        direction="out",
        status="queued",
        contact_id=contact.id if contact else None,
        line_id=line.id,
        remote_number=to,
        started_at=now,
    )
    ctx.db.add(call)
    ctx.db.flush()
    call.flags = agent_flags(
        ctx.db, ctx.org, company=(profile.name if profile else "") or ctx.org.name, reason="test"
    )
    audit(ctx.db, ctx, "call.test", "call", call.id, line=line.device)
    ctx.db.commit()
    try:
        get_dispatcher().originate(
            {
                "call_id": str(call.id),
                "org_id": str(ctx.org_id),
                "to": to,
                "line": {"id": str(line.id), "box": line.box, "device": line.device},
                "agent_id": None,
                "test": True,
            }
        )
    except DispatchError as exc:
        finish_call(ctx.db, call, status="failed", end_reason="dispatch_failed", hangup_by="system", now=now)
        ctx.db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "voice_worker_unreachable") from exc
    return _rows(ctx, [call], CallDetail)[0]


# ---------------- callbacks ----------------
class CallbackOut(ORM):
    id: uuid.UUID
    contact_id: uuid.UUID
    call_id: uuid.UUID | None
    campaign_id: uuid.UUID | None
    due_at: datetime
    requested_text: str
    status: str
    source: str
    note: str
    contact_name: str | None = None
    phone: str | None = None


class CallbackIn(BaseModel):
    contact_id: uuid.UUID
    due_at: datetime
    note: str = Field(default="", max_length=500)


@router.get("/callbacks", response_model=list[CallbackOut])
def list_callbacks(
    ctx: TenantContext = CanView,
    status_: str = Query("pending", alias="status", max_length=16),
    contact_id: uuid.UUID | None = None,
):
    stmt = (
        select(Callback, Contact.full_name, Contact.phone)
        .join(Contact, Contact.id == Callback.contact_id)
        .order_by(Callback.due_at)
        .limit(200)
    )
    if status_ != "all":
        stmt = stmt.where(Callback.status == status_)
    if contact_id:
        stmt = stmt.where(Callback.contact_id == contact_id)
    out = []
    for cb, name, phone in ctx.db.execute(stmt).all():
        row = CallbackOut.model_validate(cb)
        row.contact_name, row.phone = name, phone
        out.append(row)
    return out


@router.post("/callbacks", response_model=CallbackOut, status_code=201)
def create_callback(body: CallbackIn, ctx: TenantContext = CanEdit):
    contact = ctx.db.get(Contact, body.contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    if on_dnc(ctx.db, contact.phone):
        raise HTTPException(status.HTTP_409_CONFLICT, "dnc")
    due = body.due_at if body.due_at.tzinfo else body.due_at.replace(tzinfo=UTC)
    due = next_allowed(Rules.load(ctx.db, ctx.org), max(due, clock.now())) or due
    cb = Callback(contact_id=contact.id, due_at=due, source="manual", note=clean(body.note) or "")
    ctx.db.add(cb)
    audit(ctx.db, ctx, "callback.created", "contact", contact.id)
    ctx.db.commit()
    row = CallbackOut.model_validate(cb)
    row.contact_name, row.phone = contact.full_name, contact.phone
    return row


@router.delete("/callbacks/{callback_id}", status_code=204)
def cancel_callback(callback_id: uuid.UUID, ctx: TenantContext = CanEdit):
    cb = ctx.db.get(Callback, callback_id)
    if cb is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if cb.status == "pending":
        cb.status, cb.note = "canceled", "manual"
        audit(ctx.db, ctx, "callback.canceled", "contact", cb.contact_id)
        ctx.db.commit()
    return Response(status_code=204)
