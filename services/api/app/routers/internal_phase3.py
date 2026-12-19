"""Service-to-service endpoints for Phase 3 (X-Internal-Token; blocked by the web proxy).

* jobs worker ticks: `/internal/messaging/tick` (held messages), `/internal/automations/tick`
  (callback_due events + due automation steps), `/internal/reports/daily/tick` (daily summary).
* SIM Box: `/internal/messages/sms/inbound` (an SMS arrived on a modem).
* voice-worker agent tools during a call: free slots, book_meeting, send_whatsapp.
* voice-worker live supervision: `/internal/supervise/resolve` checks a supervisor ticket.
"""

import base64
import binascii
import logging
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import jwt
from fastapi import APIRouter, Depends, Form, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import clock
from app.automations.engine import emit_callbacks_due, run_due
from app.booking.providers import BookingError, book_meeting, free_slots
from app.config import get_settings
from app.db import SessionLocal
from app.mailer import Mail, get_mailer
from app.messaging.service import SendRequest, receive, send, send_due
from app.models import Call, ChannelSettings, Contact, MessageTemplate, Org, SimLine
from app.routers.internal import require_internal
from app.routers.reports import daily_summary_text
from app.tenancy import scope_session

log = logging.getLogger("nida.internal")
router = APIRouter(
    prefix="/internal", tags=["internal"], include_in_schema=False, dependencies=[Depends(require_internal)]
)
SUPERVISE_AUDIENCE = "nida-supervise"


def _orgs() -> list[uuid.UUID]:
    with SessionLocal() as raw:
        return list(raw.execute(select(Org.id).where(Org.is_active.is_(True))).scalars())


def _each_org(fn) -> dict:
    """Run fn(db, org, now) for every active org in its own scoped session."""
    now = clock.now()
    out: dict = {"orgs": 0, "errors": 0}
    for org_id in _orgs():
        db = scope_session(SessionLocal(), org_id)
        try:
            org = db.get(Org, org_id)
            res = fn(db, org, now) or {}
            db.commit()
            out["orgs"] += 1
            for k, v in res.items():
                if isinstance(v, int):
                    out[k] = out.get(k, 0) + v
        except Exception:  # noqa: BLE001
            db.rollback()
            out["errors"] += 1
            log.exception("phase3 tick failed for org %s", org_id)
        finally:
            db.close()
    return out


# ---------------------------------------------------------------- ticks
@router.post("/messaging/tick")
def messaging_tick() -> dict:
    return _each_org(lambda db, org, now: {"sent": send_due(db, org, now, get_settings().messaging_batch)})


@router.post("/automations/tick")
def automations_tick() -> dict:
    def one(db, org, now):
        started = emit_callbacks_due(db, org, now)
        res = run_due(db, org, now, get_settings().messaging_batch)
        return {"started": started, **res}

    return _each_org(one)


def _daily(db, org: Org, now: datetime) -> dict:
    s = db.execute(select(ChannelSettings)).scalar_one_or_none()
    if s is None or not s.daily_report_enabled:
        return {}
    local = now.astimezone(ZoneInfo(org.timezone or "Asia/Riyadh"))
    today = local.date().isoformat()
    if local.hour < s.daily_report_hour or s.daily_report_last == today:
        return {}
    s.daily_report_last = today
    text = daily_summary_text(db, org, local.date())
    sent = 0
    tpl = db.execute(
        select(MessageTemplate).where(
            MessageTemplate.channel == "whatsapp",
            MessageTemplate.name == "daily_report",
            MessageTemplate.enabled.is_(True),
        )
    ).scalar_one_or_none()
    for phone in s.daily_report_whatsapp or []:
        msg = send(
            db,
            org,
            SendRequest(
                channel="whatsapp",
                to=phone,
                body=text,
                purpose="internal",
                template=tpl,
                variables={"report": text},
            ),
            now,
        )
        sent += msg.status == "sent"
    subject = text.splitlines()[0]
    for email in s.daily_report_emails or []:
        msg = send(
            db,
            org,
            SendRequest(channel="email", to=email, body=text, subject=subject, purpose="internal"),
            now,
        )
        if msg.status != "sent":  # no SMTP key: fall back to the platform mailer
            get_mailer().send(Mail(to=email, subject=subject, text=text, meta={"kind": "daily_report"}))
            msg.status, msg.provider, msg.error = "sent", "platform_mailer", None
        sent += 1
    return {"reports": 1, "sent": sent}


@router.post("/reports/daily/tick")
def daily_report_tick() -> dict:
    return _each_org(_daily)


# ---------------------------------------------------------------- SMS from the SIM Box
class SmsIn(BaseModel):
    box: str = Field(max_length=64)
    device: str = Field(max_length=64)
    sender: str = Field(alias="from", max_length=40)
    text: str = Field("", max_length=5000)
    b64: str = Field("", max_length=10000)  # chan_quectel ${SMS_BASE64} (safer than raw text in the dialplan)
    id: str | None = Field(None, max_length=200)

    model_config = {"populate_by_name": True}


@router.post("/messages/sms/inbound/form")
def sms_inbound_form(
    box: str = Form(max_length=64),
    device: str = Form(max_length=64),
    sender: str = Form(alias="from", max_length=40),
    b64: str = Form("", max_length=10000),
    text: str = Form("", max_length=5000),
) -> dict:
    """Same as below, as the form post Asterisk's CURL() sends from the dialplan."""
    return sms_inbound(SmsIn(box=box, device=device, sender=sender, b64=b64, text=text))


@router.post("/messages/sms/inbound")
def sms_inbound(body: SmsIn) -> dict:
    with SessionLocal() as raw:
        line = raw.execute(
            select(SimLine).where(SimLine.box == body.box, SimLine.device == body.device)
        ).scalar_one_or_none()
        if line is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown_line")
        org_id, line_number = line.org_id, line.phone_number
    text = body.text
    if body.b64:
        try:
            text = base64.b64decode(body.b64, validate=False).decode("utf-8", "replace")
        except (binascii.Error, ValueError):
            text = body.text
    db = scope_session(SessionLocal(), org_id)
    try:
        org = db.get(Org, org_id)
        msg = receive(
            db,
            org,
            channel="sms",
            from_addr=body.sender,
            body=text,
            external_id=body.id,
            to_addr=line_number or body.device,
            provider="simbox",
        )
        db.commit()
        return {"ok": True, "message_id": str(msg.id) if msg else None}
    finally:
        db.close()


# ---------------------------------------------------------------- agent tools (during a call)
def _call_ctx(call_id: uuid.UUID):
    with SessionLocal() as raw:
        org_id = raw.execute(select(Call.org_id).where(Call.id == call_id)).scalar_one_or_none()
    if org_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    db = scope_session(SessionLocal(), org_id)
    call = db.get(Call, call_id)
    org = db.get(Org, org_id)
    contact = db.get(Contact, call.contact_id) if call and call.contact_id else None
    return db, org, call, contact


class SlotsIn(BaseModel):
    call_id: uuid.UUID
    day: str | None = Field(None, max_length=10)  # YYYY-MM-DD, default today
    days: int = Field(3, ge=1, le=14)


@router.post("/agent-tools/free-slots")
def tool_free_slots(body: SlotsIn) -> dict:
    db, org, _call, _contact = _call_ctx(body.call_id)
    try:
        from datetime import date

        start = date.fromisoformat(body.day) if body.day else None
        slots = free_slots(db, org, start_day=start, days=body.days, limit=12)
        db.commit()
        return {"slots": slots, "timezone": org.timezone}
    except BookingError as exc:  # the calendar can't be reached: the AI offers a call back instead
        db.commit()
        return {"slots": [], "timezone": org.timezone, "error": exc.code}
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_day") from exc
    finally:
        db.close()


class BookIn(BaseModel):
    call_id: uuid.UUID
    start: datetime
    notes: str = Field("", max_length=2000)


@router.post("/agent-tools/book-meeting")
def tool_book_meeting(body: BookIn) -> dict:
    """The AI books only inside bookable hours; it gets alternatives when the slot is taken."""
    db, org, call, contact = _call_ctx(body.call_id)
    try:
        try:
            m = book_meeting(
                db, org, contact=contact, start=body.start, notes=body.notes, booked_by="ai", call_id=call.id
            )
        except BookingError as exc:
            db.rollback()
            try:
                alternatives = free_slots(db, org, start_day=body.start.date(), days=3, limit=5)
            except BookingError:
                alternatives = []
            db.commit()
            return {"ok": False, "error": exc.code, "alternatives": alternatives}
        db.commit()
        return {
            "ok": True,
            "meeting_id": str(m.id),
            "start": m.starts_at.isoformat(),
            "end": m.ends_at.isoformat(),
            "confirmation": (m.confirmation or {}).get("channel"),
            "meet_url": m.meet_url,
        }
    finally:
        db.close()


class ToolWhatsAppIn(BaseModel):
    call_id: uuid.UUID
    text: str = Field("", max_length=1000)
    template_name: str = Field("", max_length=120)  # one of the org's WhatsApp templates (by name)


@router.post("/agent-tools/send-whatsapp")
def tool_send_whatsapp(body: ToolWhatsAppIn) -> dict:
    """Mid-call "I'll send you the location on WhatsApp". Falls back to SMS when WhatsApp can't deliver."""
    db, org, call, contact = _call_ctx(body.call_id)
    try:
        if contact is None:
            return {"ok": False, "error": "no_contact"}
        tpl = None
        if body.template_name:
            tpl = (
                db.execute(
                    select(MessageTemplate).where(
                        MessageTemplate.name == body.template_name, MessageTemplate.enabled.is_(True)
                    )
                )
                .scalars()
                .first()
            )
        req = SendRequest(
            channel="whatsapp", contact=contact, body=body.text, template=tpl, sent_by="ai", call_id=call.id
        )
        msg = send(db, org, req)
        if msg.status != "sent" and body.text:
            sms = send(
                db,
                org,
                SendRequest(channel="sms", contact=contact, body=body.text, sent_by="ai", call_id=call.id),
            )
            db.commit()
            return {
                "ok": sms.status == "sent",
                "channel": "sms",
                "status": sms.status,
                "whatsapp_error": msg.error,
            }
        db.commit()
        return {"ok": msg.status == "sent", "channel": "whatsapp", "status": msg.status, "error": msg.error}
    finally:
        db.close()


# ---------------------------------------------------------------- live supervision
def sign_supervise_ticket(
    org_id: uuid.UUID, call_id: uuid.UUID, user_id: uuid.UUID, mode: str, email: str
) -> str:
    s = get_settings()
    now = datetime.now(UTC)  # real time: JWT expiry is checked against the wall clock
    return jwt.encode(
        {
            "aud": SUPERVISE_AUDIENCE,
            "org": str(org_id),
            "call": str(call_id),
            "sub": str(user_id),
            "email": email,
            "mode": mode,
            "jti": uuid.uuid4().hex,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=s.supervise_ticket_seconds)).timestamp()),
        },
        s.secret_key,
        algorithm="HS256",
    )


class SuperviseResolveIn(BaseModel):
    ticket: str = Field(min_length=10, max_length=4000)


@router.post("/supervise/resolve")
def supervise_resolve(body: SuperviseResolveIn) -> dict:
    try:
        claims = jwt.decode(
            body.ticket, get_settings().secret_key, algorithms=["HS256"], audience=SUPERVISE_AUDIENCE
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_ticket") from exc
    db = scope_session(SessionLocal(), uuid.UUID(claims["org"]))
    try:
        call = db.get(Call, uuid.UUID(claims["call"]))
        if call is None or call.status not in ("ringing", "in_progress", "dialing"):
            raise HTTPException(status.HTTP_409_CONFLICT, "call_not_live")
        return {
            "call_id": claims["call"],
            "org_id": claims["org"],
            "user_id": claims["sub"],
            "email": claims.get("email", ""),
            "mode": claims.get("mode", "listen"),
            "jti": claims.get("jti", ""),
        }
    finally:
        db.close()
