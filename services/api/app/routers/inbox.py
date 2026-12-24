"""Unified inbox (SMS / WhatsApp / email by contact), message templates and channel settings."""

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, or_, select

from app import clock
from app.audit import audit
from app.crypto import encrypt
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.key_manager.manager import provider_health
from app.messaging import channels as ch
from app.messaging.service import (
    SendRequest,
    get_channel_settings,
    qr_linked,
    send,
    sms_lines,
    whatsapp_window_open,
)
from app.models import ApiKey, Contact, Message, MessageTemplate, User
from app.search import like_contains, phone_digits
from app.services.phone import normalize_phone
from app.text import Text

router = APIRouter(tags=["inbox"])

CHANNEL_RE = "^(sms|whatsapp|email)$"
ASSIGNEE_RE = "^(me|none|[0-9a-fA-F-]{36})$"


class MessageOut(BaseModel):
    model_config = {"from_attributes": True}
    id: uuid.UUID
    contact_id: uuid.UUID | None
    channel: str
    direction: str
    status: str
    purpose: str
    provider: str
    to_addr: str
    from_addr: str
    subject: str
    body: str
    media_type: str | None
    error: str | None
    sent_by: str
    scheduled_at: datetime | None
    sent_at: datetime | None
    seen_at: datetime | None
    created_at: datetime


def _conversation_rows(
    ctx: TenantContext,
    channel: str | None,
    q: str | None,
    unread: bool,
    limit: int,
    offset: int,
    assignee: str | None = None,
):
    db = ctx.db
    last = (
        select(Message.contact_id, func.max(Message.created_at).label("last_at"))
        .where(Message.contact_id.is_not(None))
        .group_by(Message.contact_id)
    )
    if channel:
        last = last.where(Message.channel == channel)
    last = last.subquery()
    stmt = select(Contact, last.c.last_at).join(last, last.c.contact_id == Contact.id)
    if q:
        like = like_contains(q)
        conds = [Contact.full_name.ilike(like), Contact.phone.ilike(like), Contact.email.ilike(like)]
        digits = phone_digits(q)
        if digits:  # "05x…" / "٠٥…" finds "+9665x…"
            conds.append(Contact.phone.ilike(f"%{digits}%"))
        stmt = stmt.where(or_(*conds))
    if assignee == "me":
        stmt = stmt.where(Contact.owner_user_id == ctx.user.id)
    elif assignee == "none":
        stmt = stmt.where(Contact.owner_user_id.is_(None))
    elif assignee:
        stmt = stmt.where(Contact.owner_user_id == uuid.UUID(assignee))
    unread_q = (
        select(Message.contact_id, func.count().label("n"))
        .where(Message.direction == "in", Message.seen_at.is_(None))
        .group_by(Message.contact_id)
        .subquery()
    )
    stmt = stmt.outerjoin(unread_q, unread_q.c.contact_id == Contact.id).add_columns(unread_q.c.n)
    if unread:
        stmt = stmt.where(unread_q.c.n > 0)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(last.c.last_at.desc()).limit(limit).offset(offset)).all()
    return rows, total


@router.get("/inbox/conversations")
def conversations(
    ctx: TenantContext = CanView,
    channel: str | None = Query(None, pattern=CHANNEL_RE),
    q: str | None = Query(None, max_length=100),
    unread: bool = False,
    assignee: str | None = Query(None, pattern=ASSIGNEE_RE),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict:
    """`assignee`: me | none | a team member's id (who looks after the conversation = the contact's owner)."""
    rows, total = _conversation_rows(ctx, channel, q, unread, limit, offset, assignee)
    ids = [c.id for c, _, _ in rows]
    lasts: dict[uuid.UUID, Message] = {}
    if ids:
        sub = (
            select(Message.contact_id, func.max(Message.created_at).label("m"))
            .where(Message.contact_id.in_(ids))
            .group_by(Message.contact_id)
            .subquery()
        )
        q2 = select(Message).join(
            sub, and_(Message.contact_id == sub.c.contact_id, Message.created_at == sub.c.m)
        )
        for m in ctx.db.execute(q2).scalars():
            lasts[m.contact_id] = m
    items = []
    for c, last_at, unread_n in rows:
        m = lasts.get(c.id)
        items.append(
            {
                "contact_id": str(c.id),
                "name": c.full_name,
                "phone": c.phone,
                "email": c.email,
                "opted_out": c.opted_out_at is not None,
                "owner_user_id": str(c.owner_user_id) if c.owner_user_id else None,
                "last_at": last_at.isoformat() if last_at else None,
                "unread": int(unread_n or 0),
                "last": MessageOut.model_validate(m).model_dump(mode="json") if m else None,
            }
        )
    unread_total = ctx.db.execute(
        select(func.count()).select_from(Message).where(Message.direction == "in", Message.seen_at.is_(None))
    ).scalar_one()
    return {"items": items, "total": total, "unread_total": unread_total}


def _contact(ctx: TenantContext, contact_id: uuid.UUID) -> Contact:
    c = ctx.db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return c


@router.get("/inbox/conversations/{contact_id}")
def conversation(
    contact_id: uuid.UUID, ctx: TenantContext = CanView, limit: int = Query(200, ge=1, le=500)
) -> dict:
    c = _contact(ctx, contact_id)
    msgs = list(
        ctx.db.execute(
            select(Message).where(Message.contact_id == c.id).order_by(Message.created_at.desc()).limit(limit)
        ).scalars()
    )
    msgs.reverse()
    now = clock.now()
    return {
        "contact": {
            "id": str(c.id),
            "name": c.full_name,
            "phone": c.phone,
            "email": c.email,
            "opted_out": c.opted_out_at is not None,
            "owner_user_id": str(c.owner_user_id) if c.owner_user_id else None,
        },
        "whatsapp_window_open": qr_linked(get_channel_settings(ctx.db))
        or whatsapp_window_open(ctx.db, c.id, now),
        "messages": [MessageOut.model_validate(m).model_dump(mode="json") for m in msgs],
    }


@router.post("/inbox/conversations/{contact_id}/read", status_code=204)
def mark_read(contact_id: uuid.UUID, ctx: TenantContext = CanEdit):
    _contact(ctx, contact_id)
    now = clock.now()
    for m in ctx.db.execute(
        select(Message).where(
            Message.contact_id == contact_id, Message.direction == "in", Message.seen_at.is_(None)
        )
    ).scalars():
        m.seen_at = now
    ctx.db.commit()
    return Response(status_code=204)


class AssignIn(BaseModel):
    user_id: uuid.UUID | None = None


@router.post("/inbox/conversations/{contact_id}/assign")
def assign(contact_id: uuid.UUID, body: AssignIn, ctx: TenantContext = CanEdit) -> dict:
    """Hand the conversation to a team member (or nobody). Stored as the contact's owner, like the CRM."""
    c = _contact(ctx, contact_id)
    if body.user_id is not None:
        user = ctx.db.get(User, body.user_id)
        if user is None or user.org_id != ctx.org_id or not user.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_user")
    c.owner_user_id = body.user_id
    audit(ctx.db, ctx, "conversation.assigned", "contact", c.id, user_id=str(body.user_id or ""))
    ctx.db.commit()
    return {"contact_id": str(c.id), "owner_user_id": str(body.user_id) if body.user_id else None}


class SendIn(BaseModel):
    channel: str = Field(pattern=CHANNEL_RE)
    body: str = Field("", max_length=4096)
    subject: str = Field("", max_length=300)
    template_id: uuid.UUID | None = None
    purpose: str = Field("reply", pattern="^(reply|service|promo)$")


@router.post("/inbox/conversations/{contact_id}/send", response_model=MessageOut, status_code=201)
def send_message(contact_id: uuid.UUID, body: SendIn, ctx: TenantContext = CanEdit):
    c = _contact(ctx, contact_id)
    tpl = None
    if body.template_id:
        tpl = ctx.db.get(MessageTemplate, body.template_id)
        if tpl is None or tpl.channel != body.channel:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_template")
    if not body.body.strip() and tpl is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty_message")
    msg = send(
        ctx.db,
        ctx.org,
        SendRequest(
            channel=body.channel,
            contact=c,
            body=body.body,
            subject=body.subject,
            template=tpl,
            purpose=body.purpose
            if tpl is None
            else (tpl.purpose if body.purpose == "reply" else body.purpose),
            sent_by=ctx.user.email[:32],
        ),
    )
    audit(ctx.db, ctx, "message.sent", "message", msg.id, channel=msg.channel, status=msg.status)
    ctx.db.commit()
    ctx.db.refresh(msg)
    return msg


# ---------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    name: Text = Field(min_length=1, max_length=120)
    channel: str = Field(pattern=CHANNEL_RE)
    language: str = Field("ar", pattern="^(ar|en)$")
    subject: str = Field("", max_length=300)
    body: str = Field("", max_length=4096)
    purpose: str = Field("service", pattern="^(service|promo)$")
    wa_template_name: str = Field("", max_length=200, pattern=r"^[a-z0-9_]*$")
    wa_language: str = Field("ar", max_length=16)
    wa_params: list[str] = Field(default_factory=list, max_length=10)
    enabled: bool = True


class TemplatePatch(BaseModel):
    name: Text | None = Field(None, min_length=1, max_length=120)
    language: str | None = Field(None, pattern="^(ar|en)$")
    subject: str | None = Field(None, max_length=300)
    body: str | None = Field(None, max_length=4096)
    purpose: str | None = Field(None, pattern="^(service|promo)$")
    wa_template_name: str | None = Field(None, max_length=200, pattern=r"^[a-z0-9_]*$")
    wa_language: str | None = Field(None, max_length=16)
    wa_params: list[str] | None = Field(None, max_length=10)
    enabled: bool | None = None


class TemplateOut(TemplateIn):
    model_config = {"from_attributes": True}
    id: uuid.UUID
    created_at: datetime


@router.get("/messaging/templates", response_model=list[TemplateOut])
def list_templates(ctx: TenantContext = CanView, channel: str | None = Query(None, pattern=CHANNEL_RE)):
    q = select(MessageTemplate).order_by(MessageTemplate.channel, MessageTemplate.name)
    if channel:
        q = q.where(MessageTemplate.channel == channel)
    return ctx.db.execute(q).scalars().all()


def _check_template(channel: str, body: str, wa_name: str) -> None:
    if channel == "whatsapp" and not body.strip() and not wa_name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "template_body_required")
    if channel != "whatsapp" and not body.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "template_body_required")


@router.post("/messaging/templates", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateIn, ctx: TenantContext = CanAdmin):
    _check_template(body.channel, body.body, body.wa_template_name)
    tpl = MessageTemplate(**body.model_dump())
    ctx.db.add(tpl)
    ctx.db.flush()
    audit(ctx.db, ctx, "message_template.created", "message_template", tpl.id)
    ctx.db.commit()
    ctx.db.refresh(tpl)
    return tpl


@router.patch("/messaging/templates/{tpl_id}", response_model=TemplateOut)
def update_template(tpl_id: uuid.UUID, body: TemplatePatch, ctx: TenantContext = CanAdmin):
    tpl = ctx.db.get(MessageTemplate, tpl_id)
    if tpl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(tpl, k, v)
    _check_template(tpl.channel, tpl.body, tpl.wa_template_name)
    audit(ctx.db, ctx, "message_template.updated", "message_template", tpl.id)
    ctx.db.commit()
    ctx.db.refresh(tpl)
    return tpl


@router.delete("/messaging/templates/{tpl_id}", status_code=204)
def delete_template(tpl_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    tpl = ctx.db.get(MessageTemplate, tpl_id)
    if tpl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    ctx.db.delete(tpl)
    audit(ctx.db, ctx, "message_template.deleted", "message_template", tpl_id)
    ctx.db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- channel settings + status
class ChannelSettingsIn(BaseModel):
    sms_enabled: bool | None = None
    whatsapp_enabled: bool | None = None
    email_enabled: bool | None = None
    sms_line_ids: list[uuid.UUID] | None = Field(None, max_length=50)
    whatsapp_phone_number_id: str | None = Field(None, max_length=64, pattern=r"^\d*$")
    whatsapp_verify_token: str | None = Field(None, max_length=120)
    whatsapp_app_secret: str | None = Field(None, max_length=200)  # write-only
    email_from_name: str | None = Field(None, max_length=120)
    email_reply_to: str | None = Field(None, max_length=320)
    auto_reply_opt_out: bool | None = None
    daily_report_enabled: bool | None = None
    daily_report_hour: int | None = Field(None, ge=0, le=23)
    daily_report_whatsapp: list[str] | None = Field(None, max_length=10)
    daily_report_emails: list[str] | None = Field(None, max_length=10)

    @field_validator("daily_report_whatsapp")
    @classmethod
    def _phones(cls, v):
        if v is None:
            return v
        out = []
        for p in v:
            e = normalize_phone(p)
            if not e:
                raise ValueError("invalid_phone")
            out.append(e)
        return out

    @field_validator("daily_report_emails")
    @classmethod
    def _emails(cls, v):
        if v is None:
            return v
        out = [e.strip().lower() for e in v if e.strip()]
        if any("@" not in e or len(e) > 320 for e in out):
            raise ValueError("invalid_email")
        return out


def _settings_out(ctx: TenantContext) -> dict:
    s = get_channel_settings(ctx.db)
    from app.config import get_settings

    return {
        "sms_enabled": s.sms_enabled,
        "whatsapp_enabled": s.whatsapp_enabled,
        "email_enabled": s.email_enabled,
        "sms_line_ids": [str(x) for x in s.sms_line_ids or []],
        "whatsapp_phone_number_id": s.whatsapp_phone_number_id,
        "whatsapp_verify_token": s.whatsapp_verify_token,
        "whatsapp_app_secret_set": bool(s.whatsapp_app_secret_enc),
        "whatsapp_webhook_url": f"{get_settings().public_api_base}/webhooks/whatsapp/{ctx.org_id}",
        "email_from_name": s.email_from_name,
        "email_reply_to": s.email_reply_to,
        "auto_reply_opt_out": s.auto_reply_opt_out,
        "daily_report_enabled": s.daily_report_enabled,
        "daily_report_hour": s.daily_report_hour,
        "daily_report_whatsapp": s.daily_report_whatsapp or [],
        "daily_report_emails": s.daily_report_emails or [],
        "daily_report_last": s.daily_report_last,
        "transport": get_settings().messaging_transport,
    }


@router.get("/messaging/settings")
def get_messaging_settings(ctx: TenantContext = CanView) -> dict:
    out = _settings_out(ctx)
    if ctx.role.value in ("viewer", "agent"):
        out.pop("whatsapp_verify_token", None)
    ctx.db.commit()
    return out


@router.put("/messaging/settings")
def put_messaging_settings(body: ChannelSettingsIn, ctx: TenantContext = CanAdmin) -> dict:
    s = get_channel_settings(ctx.db)
    data = body.model_dump(exclude_unset=True)
    secret = data.pop("whatsapp_app_secret", None)
    if secret is not None:
        s.whatsapp_app_secret_enc = encrypt(secret.strip()) if secret.strip() else ""
    if "sms_line_ids" in data and data["sms_line_ids"] is not None:
        data["sms_line_ids"] = [str(x) for x in data["sms_line_ids"]]
    for k, v in data.items():
        if v is not None:
            setattr(s, k, v)
    audit(
        ctx.db,
        ctx,
        "channel_settings.updated",
        "channel_settings",
        s.id,
        fields=sorted(body.model_fields_set),
    )
    ctx.db.commit()
    return _settings_out(ctx)


@router.get("/messaging/channels")
def channel_status(ctx: TenantContext = CanView) -> dict:
    """Is each channel ready? Used by the inbox composer and the settings screen."""
    s = get_channel_settings(ctx.db)
    keys = list(
        ctx.db.execute(select(ApiKey).where(ApiKey.provider.in_(("whatsapp_cloud", "smtp")))).scalars()
    )
    by = {p: [k for k in keys if k.provider == p] for p in ("whatsapp_cloud", "smtp")}
    lines = sms_lines(ctx.db)
    fake = ch.is_fake()

    def state(enabled: bool, ready: bool, health: str) -> dict:
        return {
            "enabled": enabled,
            "ready": enabled and (ready or fake),
            "health": "green" if fake else health,
        }

    out = {
        "sms": state(
            s.sms_enabled,
            bool(lines),
            "green" if any(ln.status == "online" for ln in lines) else ("yellow" if lines else "unknown"),
        ),
        "whatsapp": state(
            s.whatsapp_enabled,
            bool(by["whatsapp_cloud"]) or qr_linked(s),
            "green" if qr_linked(s) else provider_health(by["whatsapp_cloud"]),
        ),
        "email": state(s.email_enabled, bool(by["smtp"]), provider_health(by["smtp"])),
        "fake": fake,
    }
    ctx.db.commit()
    return out
