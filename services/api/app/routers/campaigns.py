"""Campaigns: pick leads (tags / contacts), an agent, a schedule window, pacing and retries."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select

from app import clock
from app.audit import audit
from app.calls.dialer import local_day_start
from app.compliance.engine import check_contact, get_settings, parse_hhmm
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import Agent, Call, Campaign, CampaignLead, Contact, ContactTag, SimLine, Tag
from app.schemas import ORM, clean
from app.text import Text

router = APIRouter(prefix="/campaigns", tags=["campaigns"])
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
RECHECKABLE = ("no_consent", "dnc", "no_phone")


class Audience(BaseModel):
    tag_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    contact_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5000)
    all_contacts: bool = False


class CampaignIn(Audience):
    name: Text = Field(min_length=1, max_length=200)
    purpose: Literal["promo", "service", "reminder"] = "promo"
    agent_id: uuid.UUID | None = None
    reason: str = Field(default="", max_length=500)
    line_ids: list[uuid.UUID] = Field(default_factory=list, max_length=64)
    days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6], max_length=7)
    window_start: str = Field(default="10:00", pattern=HHMM)
    window_end: str = Field(default="20:00", pattern=HHMM)
    start_at: datetime | None = None
    end_at: datetime | None = None
    max_concurrent: int = Field(default=1, ge=1, le=50)
    daily_limit: int = Field(default=50, ge=1, le=5000)
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_minutes: int = Field(default=120, ge=5, le=7 * 24 * 60)
    no_answer_action: Literal["retry", "skip"] = "retry"
    voicemail_action: Literal["retry", "hangup", "message"] = "retry"
    voicemail_message: str = Field(default="", max_length=400)

    @field_validator("days")
    @classmethod
    def _days(cls, v):
        if any(d not in range(7) for d in v):
            raise ValueError("invalid_days")
        return sorted(set(v))

    @model_validator(mode="after")
    def _window(self):
        if parse_hhmm(self.window_start) >= parse_hhmm(self.window_end):
            raise ValueError("start_after_end")
        return self


class CampaignPatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=200)
    purpose: Literal["promo", "service", "reminder"] | None = None
    agent_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)
    line_ids: list[uuid.UUID] | None = None
    days: list[int] | None = None
    window_start: str | None = Field(default=None, pattern=HHMM)
    window_end: str | None = Field(default=None, pattern=HHMM)
    start_at: datetime | None = None
    end_at: datetime | None = None
    max_concurrent: int | None = Field(default=None, ge=1, le=50)
    daily_limit: int | None = Field(default=None, ge=1, le=5000)
    max_attempts: int | None = Field(default=None, ge=1, le=10)
    retry_minutes: int | None = Field(default=None, ge=5, le=7 * 24 * 60)
    no_answer_action: Literal["retry", "skip"] | None = None
    voicemail_action: Literal["retry", "hangup", "message"] | None = None
    voicemail_message: str | None = Field(default=None, max_length=400)


class Stats(BaseModel):
    total: int = 0
    pending: int = 0
    calling: int = 0
    done: int = 0
    failed: int = 0
    blocked: int = 0
    callback: int = 0
    canceled: int = 0
    calls_today: int = 0
    answered_today: int = 0
    blocked_reasons: dict[str, int] = {}


class CampaignOut(ORM):
    id: uuid.UUID
    name: str
    status: str
    purpose: str
    agent_id: uuid.UUID | None
    reason: str
    tag_ids: list
    line_ids: list
    days: list
    window_start: str
    window_end: str
    start_at: datetime | None
    end_at: datetime | None
    max_concurrent: int
    daily_limit: int
    max_attempts: int
    retry_minutes: int
    no_answer_action: str
    voicemail_action: str
    voicemail_message: str = ""
    paused_reason: str | None
    started_at: datetime | None
    created_at: datetime
    stats: Stats = Stats()


class LeadRow(BaseModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    full_name: str
    phone: str | None
    status: str
    attempts: int
    next_attempt_at: datetime | None
    last_outcome: str | None
    block_reason: str | None


class LeadPage(BaseModel):
    items: list[LeadRow]
    total: int


def _stats(ctx: TenantContext, ids: list[uuid.UUID]) -> dict[uuid.UUID, Stats]:
    out = {i: Stats() for i in ids}
    if not ids:
        return out
    for cid, st, n in ctx.db.execute(
        select(CampaignLead.campaign_id, CampaignLead.status, func.count())
        .where(CampaignLead.campaign_id.in_(ids))
        .group_by(CampaignLead.campaign_id, CampaignLead.status)
    ).all():
        s = out[cid]
        if hasattr(s, st):
            setattr(s, st, n)
        s.total += n
    for cid, reason, n in ctx.db.execute(
        select(CampaignLead.campaign_id, CampaignLead.block_reason, func.count())
        .where(CampaignLead.campaign_id.in_(ids), CampaignLead.status == "blocked")
        .group_by(CampaignLead.campaign_id, CampaignLead.block_reason)
    ).all():
        out[cid].blocked_reasons[reason or "other"] = n
    day = local_day_start(ctx.org, clock.now())
    for cid, total, answered in ctx.db.execute(
        select(Call.campaign_id, func.count(), func.count(Call.answered_at))
        .where(Call.campaign_id.in_(ids), Call.created_at >= day)
        .group_by(Call.campaign_id)
    ).all():
        out[cid].calls_today, out[cid].answered_today = total, answered
    return out


def _out(ctx: TenantContext, camps: list[Campaign]) -> list[CampaignOut]:
    stats = _stats(ctx, [c.id for c in camps])
    rows = []
    for c in camps:
        row = CampaignOut.model_validate(c)
        row.stats = stats[c.id]
        rows.append(row)
    return rows


def _get(ctx: TenantContext, campaign_id: uuid.UUID) -> Campaign:
    c = ctx.db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return c


def _audience(ctx: TenantContext, a: Audience) -> list[Contact]:
    for tag_id in a.tag_ids:
        if ctx.db.get(Tag, tag_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    stmt = select(Contact)
    if not a.all_contacts:
        conds = []
        if a.tag_ids:
            conds.append(
                Contact.id.in_(select(ContactTag.contact_id).where(ContactTag.tag_id.in_(a.tag_ids)))
            )
        if a.contact_ids:
            conds.append(Contact.id.in_(a.contact_ids))
        if not conds:
            return []
        stmt = stmt.where(or_(*conds))
    return list(ctx.db.execute(stmt.order_by(Contact.created_at)).scalars())


def _check_lines(ctx: TenantContext, line_ids: list[uuid.UUID]) -> None:
    for lid in line_ids:
        if ctx.db.get(SimLine, lid) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")


class PreviewIn(Audience):
    purpose: Literal["promo", "service", "reminder"] = "promo"


@router.post("/preview")
def preview(body: PreviewIn, ctx: TenantContext = CanView) -> dict:
    """How many of these leads can actually be called (consent, DNC, phone)."""
    counts = {"total": 0, "eligible": 0, "no_consent": 0, "dnc": 0, "no_phone": 0}
    for c in _audience(ctx, body):
        counts["total"] += 1
        d = check_contact(ctx.db, c, purpose=body.purpose)
        counts["eligible" if d.allowed else d.reason] += 1
    return counts


def add_leads(ctx: TenantContext, camp: Campaign, a: Audience) -> dict:
    existing = {
        cid: lead
        for cid, lead in (
            (row.contact_id, row)
            for row in ctx.db.execute(
                select(CampaignLead).where(CampaignLead.campaign_id == camp.id)
            ).scalars()
        )
    }
    added = rechecked = blocked = 0
    for contact in _audience(ctx, a):
        d = check_contact(ctx.db, contact, purpose=camp.purpose)
        lead = existing.get(contact.id)
        if lead is None:
            ctx.db.add(
                CampaignLead(
                    campaign_id=camp.id,
                    contact_id=contact.id,
                    status="pending" if d.allowed else "blocked",
                    block_reason=None if d.allowed else d.reason,
                )
            )
            added += 1
            blocked += 0 if d.allowed else 1
        elif lead.status == "blocked" and lead.block_reason in RECHECKABLE and d.allowed:
            lead.status, lead.block_reason = "pending", None
            rechecked += 1
    return {"added": added, "unblocked": rechecked, "blocked": blocked}


@router.get("", response_model=list[CampaignOut])
def list_campaigns(ctx: TenantContext = CanView):
    return _out(ctx, list(ctx.db.execute(select(Campaign).order_by(Campaign.created_at.desc())).scalars()))


def _check_agent(ctx: TenantContext, agent_id: uuid.UUID | None) -> None:
    """The agent must exist in this company (tenant filter applies to the lookup)."""
    if agent_id is not None and ctx.db.get(Agent, agent_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")


@router.post("", response_model=CampaignOut, status_code=201)
def create_campaign(body: CampaignIn, ctx: TenantContext = CanEdit):
    _check_lines(ctx, body.line_ids)
    _check_agent(ctx, body.agent_id)
    data = body.model_dump(exclude={"contact_ids", "all_contacts"})
    data["name"] = clean(data["name"]) or "Campaign"
    data["reason"] = clean(data["reason"]) or ""
    data["voicemail_message"] = clean(data.get("voicemail_message") or "") or ""
    data["tag_ids"] = [str(x) for x in body.tag_ids]
    data["line_ids"] = [str(x) for x in body.line_ids]
    camp = Campaign(**data)
    ctx.db.add(camp)
    ctx.db.flush()
    result = add_leads(ctx, camp, body)
    audit(ctx.db, ctx, "campaign.created", "campaign", camp.id, **result)
    ctx.db.commit()
    return _out(ctx, [camp])[0]


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: uuid.UUID, ctx: TenantContext = CanView):
    return _out(ctx, [_get(ctx, campaign_id)])[0]


@router.patch("/{campaign_id}", response_model=CampaignOut)
def update_campaign(campaign_id: uuid.UUID, body: CampaignPatch, ctx: TenantContext = CanEdit):
    camp = _get(ctx, campaign_id)
    changes = body.model_dump(exclude_unset=True)
    if "agent_id" in changes:
        _check_agent(ctx, changes["agent_id"])
    if "line_ids" in changes:
        _check_lines(ctx, changes["line_ids"] or [])
        changes["line_ids"] = [str(x) for x in changes["line_ids"] or []]
    if "days" in changes:
        if any(d not in range(7) for d in changes["days"] or []):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_days")
        changes["days"] = sorted(set(changes["days"] or []))
    if "voicemail_message" in changes:
        changes["voicemail_message"] = changes["voicemail_message"] or ""
    for k, v in changes.items():
        setattr(
            camp, k, clean(v) if isinstance(v, str) and k in ("name", "reason", "voicemail_message") else v
        )
    if parse_hhmm(camp.window_start) >= parse_hhmm(camp.window_end):
        ctx.db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start_after_end")
    audit(ctx.db, ctx, "campaign.updated", "campaign", camp.id, fields=sorted(changes))
    ctx.db.commit()
    return _out(ctx, [camp])[0]


@router.post("/{campaign_id}/leads")
def campaign_add_leads(campaign_id: uuid.UUID, body: Audience, ctx: TenantContext = CanEdit) -> dict:
    """Add more leads, and re-check blocked ones (e.g. consent was added since)."""
    camp = _get(ctx, campaign_id)
    if not (body.tag_ids or body.contact_ids or body.all_contacts):
        body = Audience(tag_ids=[uuid.UUID(t) for t in camp.tag_ids or []])
    result = add_leads(ctx, camp, body)
    if camp.status == "completed" and result["added"] + result["unblocked"]:
        camp.status = "paused"
    audit(ctx.db, ctx, "campaign.leads_added", "campaign", camp.id, **result)
    ctx.db.commit()
    return result


@router.get("/{campaign_id}/leads", response_model=LeadPage)
def campaign_leads(
    campaign_id: uuid.UUID,
    ctx: TenantContext = CanView,
    status_: str | None = Query(None, alias="status", max_length=16),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    _get(ctx, campaign_id)
    stmt = (
        select(CampaignLead, Contact.full_name, Contact.phone)
        .join(Contact, Contact.id == CampaignLead.contact_id)
        .where(CampaignLead.campaign_id == campaign_id)
    )
    if status_:
        stmt = stmt.where(CampaignLead.status == status_)
    total = ctx.db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = ctx.db.execute(
        stmt.order_by(CampaignLead.updated_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return LeadPage(
        total=total,
        items=[
            LeadRow(
                id=lead.id,
                contact_id=lead.contact_id,
                full_name=name,
                phone=phone,
                status=lead.status,
                attempts=lead.attempts,
                next_attempt_at=lead.next_attempt_at,
                last_outcome=lead.last_outcome,
                block_reason=lead.block_reason,
            )
            for lead, name, phone in rows
        ],
    )


@router.post("/{campaign_id}/start", response_model=CampaignOut)
def start_campaign(campaign_id: uuid.UUID, ctx: TenantContext = CanEdit):
    camp = _get(ctx, campaign_id)
    if camp.status == "running":
        return _out(ctx, [camp])[0]
    if get_settings(ctx.db).calls_paused:
        raise HTTPException(status.HTTP_409_CONFLICT, "calls_paused")
    pending = ctx.db.execute(
        select(func.count()).where(CampaignLead.campaign_id == camp.id, CampaignLead.status == "pending")
    ).scalar_one()
    if pending == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "no_callable_leads")
    lines = ctx.db.execute(
        select(func.count()).where(SimLine.enabled.is_(True), SimLine.direction.in_(("both", "outbound")))
    ).scalar_one()
    if lines == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "no_lines")
    camp.status, camp.paused_reason = "running", None
    camp.started_at = camp.started_at or clock.now()
    audit(ctx.db, ctx, "campaign.started", "campaign", camp.id)
    ctx.db.commit()
    return _out(ctx, [camp])[0]


@router.post("/{campaign_id}/pause", response_model=CampaignOut)
def pause_campaign(campaign_id: uuid.UUID, ctx: TenantContext = CanEdit):
    camp = _get(ctx, campaign_id)
    if camp.status == "running":
        camp.status, camp.paused_reason = "paused", "manual"
        audit(ctx.db, ctx, "campaign.paused", "campaign", camp.id)
        ctx.db.commit()
    return _out(ctx, [camp])[0]


@router.delete("/{campaign_id}", status_code=204)
def delete_campaign(campaign_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    camp = _get(ctx, campaign_id)
    if camp.status == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "pause_first")
    ctx.db.delete(camp)
    audit(ctx.db, ctx, "campaign.deleted", "campaign", campaign_id)
    ctx.db.commit()
    return Response(status_code=204)
