"""Phones (SIM Box lines): each modem + SIM, its health, daily cap and calls today."""

import re
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.audit import audit
from app.billing import limits
from app.calls import reputation
from app.calls.alerts import get_phone_settings
from app.calls.dialer import local_day_start
from app.calls.watchdog import resolve_incident
from app.deps import CanAdmin, CanView, TenantContext
from app.models import ACTIVE_CALL_STATUSES, Call, Metric, SimLine, WatchdogIncident
from app.schemas import ORM, clean
from app.services.phone import normalize_phone, org_region
from app.text import Text

router = APIRouter(prefix="/lines", tags=["lines"])
STALE = timedelta(minutes=2)

_DEVICE = r"^[A-Za-z0-9_.-]{1,64}$"


def count_lines(db, org_id: uuid.UUID) -> int:
    """Phone lines that count toward the plan (Phase 5 limits): every enabled line of the company."""
    q = select(func.count()).select_from(SimLine).where(SimLine.org_id == org_id, SimLine.enabled.is_(True))
    return int(db.execute(q).scalar_one())


limits.register_counter(Metric.lines.value, count_lines)


class LineIn(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    box: str = Field(default="main", pattern=_DEVICE)
    device: str = Field(pattern=_DEVICE)
    phone_number: str = Field(default="", max_length=32)
    operator: str = Field(default="", max_length=64)
    enabled: bool = True
    direction: Literal["both", "outbound", "inbound"] = "both"
    daily_cap: int = Field(default=40, ge=1, le=1000)
    rest_seconds: int = Field(default=90, ge=0, le=3600)
    inbound_agent_id: uuid.UUID | None = None


class LinePatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=120)
    phone_number: str | None = Field(default=None, max_length=32)
    operator: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None
    direction: Literal["both", "outbound", "inbound"] | None = None
    daily_cap: int | None = Field(default=None, ge=1, le=1000)
    rest_seconds: int | None = Field(default=None, ge=0, le=3600)
    inbound_agent_id: uuid.UUID | None = None


class LineOut(ORM):
    id: uuid.UUID
    name: str
    box: str
    device: str
    phone_number: str
    operator: str
    enabled: bool
    direction: str
    status: str
    signal: int | None
    volte: bool | None
    daily_cap: int
    rest_seconds: int
    inbound_agent_id: uuid.UUID | None
    last_seen_at: datetime | None
    last_error: str | None
    calls_today: int = 0
    answered_today: int = 0
    in_call: bool = False
    health: str = "unknown"
    # 3.9 SIM reputation
    rested_until: datetime | None = None
    rest_reason: str | None = None
    rest_answer_rate: int | None = None
    resting: bool = False
    recent_answer_rate: int | None = None  # % over the recent sample (None = too few calls yet)
    recent_calls: int = 0


def line_health(line: SimLine, now: datetime, calls_today: int) -> str:
    """green ready · yellow resting/at cap/stale · red offline/error/off · unknown never reported."""
    if not line.enabled or line.status in ("offline", "error"):
        return "red"
    if line.last_seen_at is None or line.status == "unknown":
        return "unknown"
    if now - line.last_seen_at > STALE or calls_today >= line.daily_cap or line.volte is False:
        return "yellow"
    if reputation.is_resting(line, now):
        return "yellow"
    return "green"


def _rows(ctx: TenantContext, lines: list[SimLine]) -> list[LineOut]:
    now = clock.now()
    ids = [ln.id for ln in lines]
    if not ids:
        return []
    day = local_day_start(ctx.org, now)
    stats = {
        lid: (total, answered)
        for lid, total, answered in ctx.db.execute(
            select(Call.line_id, func.count(), func.count(Call.answered_at))
            .where(Call.line_id.in_(ids), Call.created_at >= day)
            .group_by(Call.line_id)
        ).all()
    }
    busy = set(
        ctx.db.execute(
            select(Call.line_id).where(Call.line_id.in_(ids), Call.status.in_(ACTIVE_CALL_STATUSES))
        ).scalars()
    )
    settings = get_phone_settings(ctx.db, create=False)
    out = []
    for ln in lines:
        total, answered = stats.get(ln.id, (0, 0))
        row = LineOut.model_validate(ln)
        row.calls_today, row.answered_today, row.in_call = total, answered, ln.id in busy
        row.health = line_health(ln, now, total)
        row.resting = reputation.is_resting(ln, now)
        if not row.resting:
            row.rested_until, row.rest_reason = None, None
        row.recent_answer_rate, row.recent_calls = reputation.recent_rate(ctx.db, ln, settings)
        out.append(row)
    return out


def _get(ctx: TenantContext, line_id: uuid.UUID) -> SimLine:
    line = ctx.db.get(SimLine, line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return line


@router.get("", response_model=list[LineOut])
def list_lines(ctx: TenantContext = CanView):
    return _rows(ctx, list(ctx.db.execute(select(SimLine).order_by(SimLine.name)).scalars()))


def _line_number(ctx: TenantContext, raw: str | None) -> str:
    """The SIM's own number in E.164 (optional; 422 invalid_phone when typed but unreadable)."""
    if not raw or not raw.strip():
        return ""
    e164 = normalize_phone(raw, org_region(ctx.db))
    if not e164:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_phone")
    return e164


@router.post("", response_model=LineOut, status_code=201)
def create_line(body: LineIn, ctx: TenantContext = CanAdmin):
    limits.check(ctx.db, ctx.org_id, Metric.lines.value)  # plan line limit (402 when full)
    data = body.model_dump()
    data["name"] = clean(data["name"]) or data["device"]
    data["phone_number"] = _line_number(ctx, data["phone_number"])
    line = SimLine(**data)
    ctx.db.add(line)
    try:
        ctx.db.flush()
    except IntegrityError as exc:
        ctx.db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "line_taken") from exc
    audit(ctx.db, ctx, "line.created", "sim_line", line.id, device=line.device)
    ctx.db.commit()
    return _rows(ctx, [line])[0]


# ---------------------------------------------------------------- protection settings (3.9 / 3.10 / 3.14)
_PHONE = r"^\+?[0-9]{8,15}$"
_EMAIL = r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$"


class ProtectionOut(ORM):
    missed_call_callback: bool
    missed_call_window_minutes: int
    reputation_enabled: bool
    reputation_min_answer_rate: int
    reputation_min_sample: int
    reputation_window_calls: int
    reputation_rest_hours: int
    watchdog_alerts: bool
    alert_whatsapp: list[str]
    alert_emails: list[str]


class ProtectionPatch(BaseModel):
    missed_call_callback: bool | None = None
    missed_call_window_minutes: int | None = Field(default=None, ge=5, le=1440)
    reputation_enabled: bool | None = None
    reputation_min_answer_rate: int | None = Field(default=None, ge=1, le=90)
    reputation_min_sample: int | None = Field(default=None, ge=5, le=500)
    reputation_window_calls: int | None = Field(default=None, ge=5, le=500)
    reputation_rest_hours: int | None = Field(default=None, ge=1, le=168)
    watchdog_alerts: bool | None = None
    alert_whatsapp: list[str] | None = Field(default=None, max_length=10)
    alert_emails: list[str] | None = Field(default=None, max_length=10)

    @field_validator("alert_whatsapp")
    @classmethod
    def _phones(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        out = []
        for raw in v:
            p = normalize_phone(raw) if raw and raw.strip() else None
            if raw and raw.strip() and not p:
                raise ValueError("invalid_phone")
            if p and p not in out:
                out.append(p)
        return out

    @field_validator("alert_emails")
    @classmethod
    def _emails(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        out = []
        for raw in v:
            e = (raw or "").strip().lower()
            if not e:
                continue
            if not re.match(_EMAIL, e):
                raise ValueError("invalid_email")
            if e not in out:
                out.append(e)
        return out


@router.get("/protection", response_model=ProtectionOut)
def get_protection(ctx: TenantContext = CanView):
    return get_phone_settings(ctx.db, create=False)


@router.put("/protection", response_model=ProtectionOut)
def update_protection(body: ProtectionPatch, ctx: TenantContext = CanAdmin):
    row = get_phone_settings(ctx.db)
    changes = body.model_dump(exclude_unset=True)
    if (
        changes.get("reputation_window_calls") is not None
        and changes.get("reputation_min_sample", row.reputation_min_sample)
        > changes["reputation_window_calls"]
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "sample_larger_than_window")
    for k, v in changes.items():
        if v is not None:
            setattr(row, k, v)
    if row.reputation_min_sample > row.reputation_window_calls:
        row.reputation_min_sample = row.reputation_window_calls
    audit(ctx.db, ctx, "phones.protection_updated", "phone_settings", row.id, fields=sorted(changes))
    ctx.db.commit()
    return row


class IncidentOut(ORM):
    id: uuid.UUID
    kind: str
    target: str
    title: str
    status: str
    opened_at: datetime
    last_bad_at: datetime
    resolved_at: datetime | None
    count: int
    actions: list
    detail: str


@router.get("/incidents", response_model=list[IncidentOut])
def list_incidents(include_resolved: bool = False, ctx: TenantContext = CanView):
    """Watchdog incidents (3.14): open ones first; resolved ones from the last 7 days on request."""
    q = select(WatchdogIncident)
    if include_resolved:
        q = q.where(
            (WatchdogIncident.status == "open")
            | (WatchdogIncident.opened_at >= clock.now() - timedelta(days=7))
        )
    else:
        q = q.where(WatchdogIncident.status == "open")
    rows = ctx.db.execute(q.order_by(WatchdogIncident.opened_at.desc()).limit(50)).scalars().all()
    return sorted(rows, key=lambda r: r.status != "open")


@router.post("/{line_id}/wake", response_model=LineOut)
def wake_line(line_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    """End a SIM rest early (3.9). The line starts a fresh answer-rate sample."""
    line = _get(ctx, line_id)
    now = clock.now()
    reputation.wake(line, now)
    resolve_incident(ctx.db, ctx.org, "sim_rested", str(line.id), now, notify=False)
    audit(ctx.db, ctx, "line.woken", "sim_line", line.id)
    ctx.db.commit()
    return _rows(ctx, [line])[0]


@router.patch("/{line_id}", response_model=LineOut)
def update_line(line_id: uuid.UUID, body: LinePatch, ctx: TenantContext = CanAdmin):
    line = _get(ctx, line_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("enabled") and not line.enabled:
        limits.check(ctx.db, ctx.org_id, Metric.lines.value)  # switching a line back on takes a slot
    if "phone_number" in changes:
        changes["phone_number"] = _line_number(ctx, changes["phone_number"])
    for k, v in changes.items():
        setattr(line, k, clean(v) if isinstance(v, str) else v)
    audit(ctx.db, ctx, "line.updated", "sim_line", line.id, fields=sorted(changes))
    ctx.db.commit()
    return _rows(ctx, [line])[0]


@router.delete("/{line_id}", status_code=204)
def delete_line(line_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    line = _get(ctx, line_id)
    ctx.db.delete(line)
    audit(ctx.db, ctx, "line.deleted", "sim_line", line_id)
    ctx.db.commit()
    return Response(status_code=204)
