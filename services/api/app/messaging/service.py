"""Messaging service: the one place that sends and receives SMS, WhatsApp and email.

`send()` enforces, in this order (docs/COMPLIANCE.md):
  1. the channel is switched on for the org;
  2. the contact has an address for it (mobile number for SMS/WhatsApp, email for email);
  3. opt-out / Do-Not-Call (every channel, every purpose except the opt-out confirmation);
  4. promotional messages need provable consent for that channel (or "all");
  5. WhatsApp's 24-hour customer-service window: free text only within 24 h of the customer's last
     message, otherwise an approved template is required;
  6. allowed hours + prayer pause (`respect_hours`, used by automations / campaigns): outside them the
     message is queued and the outbox tick sends it at the next allowed minute.
Then it delivers through the channel adapter with key rotation / line fallback, and writes the
message + a timeline event.
"""

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.compliance.engine import Rules, check_time, on_dnc
from app.config import get_settings
from app.crypto import decrypt
from app.key_manager import KeyManager
from app.key_manager.adapters import PROVIDERS
from app.key_manager.errors import AllProvidersFailed, ProviderError
from app.key_manager.manager import CallResult
from app.messaging import channels as ch
from app.messaging import wa_bridge
from app.messaging.optout import CONFIRM_TEXT, is_opt_out, opt_out_contact
from app.models import (
    ChannelSettings,
    Consent,
    Contact,
    ContactEvent,
    Message,
    MessageTemplate,
    Org,
    SimLine,
)
from app.services.phone import normalize_phone, phone_kind
from app.singleton import save_first

log = logging.getLogger("nida.messaging")

WHATSAPP_WINDOW = timedelta(hours=24)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MessagingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def get_channel_settings(db: Session) -> ChannelSettings:
    row = db.execute(select(ChannelSettings)).scalar_one_or_none()
    if row is None:
        row = ChannelSettings()
        row = save_first(db, row)
    return row


# --------------------------------------------------------------------------- templates
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*\}\}")


def template_vars(db: Session, org: Org, contact: Contact | None, extra: dict | None = None) -> dict:
    name = (contact.full_name if contact else "") or ""
    out = {
        "name": name,
        "first_name": name.split(" ")[0] if name else "",
        "phone": (contact.phone if contact else "") or "",
        "email": (contact.email if contact else "") or "",
        "city": (contact.city if contact else "") or "",
        "company": org.name,
    }
    out.update({k: "" if v is None else str(v) for k, v in (extra or {}).items()})
    return out


def render(text: str, variables: dict) -> str:
    return _PLACEHOLDER.sub(lambda m: variables.get(m.group(1), ""), text or "")


# --------------------------------------------------------------------------- checks
def has_channel_consent(db: Session, contact_id: uuid.UUID, channel: str) -> bool:
    latest = db.execute(
        select(Consent.status)
        .where(Consent.contact_id == contact_id, Consent.channel.in_(("all", channel)))
        .order_by(Consent.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return latest == "granted"


def last_inbound(db: Session, contact_id: uuid.UUID, channel: str) -> datetime | None:
    return db.execute(
        select(Message.created_at)
        .where(Message.contact_id == contact_id, Message.channel == channel, Message.direction == "in")
        .order_by(Message.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def whatsapp_window_open(db: Session, contact_id: uuid.UUID | None, now: datetime) -> bool:
    if contact_id is None:
        return False
    last = last_inbound(db, contact_id, "whatsapp")
    return last is not None and now - last < WHATSAPP_WINDOW


def address_for(contact: Contact | None, channel: str, to: str | None = None) -> str | None:
    raw = to if to else (contact.email if channel == "email" else contact.phone) if contact else None
    if not raw:
        return None
    if channel == "email":
        raw = raw.strip().lower()
        return raw if EMAIL_RE.match(raw) else None
    e164 = normalize_phone(raw, get_settings().default_country)
    if not e164 or phone_kind(e164) == "landline":
        return None  # SMS / WhatsApp need a mobile number
    return e164


def unsubscribe_token(org_id: uuid.UUID, contact_id: uuid.UUID) -> str:
    return jwt.encode(
        {"o": str(org_id), "c": str(contact_id), "p": "unsub"}, get_settings().secret_key, "HS256"
    )


def read_unsubscribe_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    try:
        data = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
        if data.get("p") != "unsub":
            return None
        return uuid.UUID(data["o"]), uuid.UUID(data["c"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


# --------------------------------------------------------------------------- send
@dataclass
class SendRequest:
    channel: str
    contact: Contact | None = None
    to: str | None = None
    body: str = ""
    subject: str = ""
    template: MessageTemplate | None = None
    variables: dict | None = None
    purpose: str = "service"  # promo | service | reply | internal | optout_confirm
    sent_by: str = "system"
    respect_hours: bool = False
    audio: bytes | None = None
    audio_mime: str = "audio/mpeg"
    call_id: uuid.UUID | None = None
    automation_run_id: uuid.UUID | None = None


def send(db: Session, org: Org, req: SendRequest, now: datetime | None = None) -> Message:
    """Check, record and deliver one message. Never raises for business rules: the returned message
    says `blocked` (with `error` = reason), `queued`, `sent` or `failed`."""
    now = now or clock.now()
    if req.channel not in ("sms", "whatsapp", "email"):
        raise MessagingError("unknown_channel")
    settings = get_channel_settings(db)
    contact = req.contact
    variables = template_vars(db, org, contact, req.variables)
    tpl = req.template
    body = render(req.body or (tpl.body if tpl else ""), variables)
    subject = render(req.subject or (tpl.subject if tpl else ""), variables)
    purpose = req.purpose if not tpl or req.purpose != "service" else (tpl.purpose or "service")
    msg = Message(
        contact_id=contact.id if contact else None,
        channel=req.channel,
        direction="out",
        status="queued",
        purpose=purpose,
        body=body[:20000],
        subject=subject[:300],
        template_id=tpl.id if tpl else None,
        sent_by=(req.sent_by or "system")[:32],
        call_id=req.call_id,
        automation_run_id=req.automation_run_id,
        media_type="audio" if req.audio else None,
        meta={"variables": variables} if tpl else {},
    )
    db.add(msg)
    addr = address_for(contact, req.channel, req.to)
    msg.to_addr = addr or (req.to or "")[:320]

    def block(reason: str) -> Message:
        msg.status, msg.error = "blocked", reason
        _timeline(db, msg, contact)
        db.flush()
        return msg

    if not getattr(settings, f"{req.channel}_enabled"):
        return block("channel_off")
    if not addr:
        return block("no_address")
    if (
        not body.strip()
        and not req.audio
        and not (req.channel == "whatsapp" and tpl and tpl.wa_template_name)
    ):
        return block("empty_message")
    if purpose not in ("internal", "optout_confirm") and contact is not None:
        if contact.opted_out_at is not None or on_dnc(db, contact.phone):
            return block("opted_out")
        if purpose == "promo" and not has_channel_consent(db, contact.id, req.channel):
            return block("no_consent")
    wa_template = None
    if req.channel == "whatsapp":
        # A phone linked by QR is a normal WhatsApp account: no 24-hour rule, no templates needed.
        window = qr_linked(settings) or whatsapp_window_open(db, contact.id if contact else None, now)
        if not window and tpl and tpl.wa_template_name:
            params = [variables.get(p, "") for p in (tpl.wa_params or [])]
            wa_template = {
                "name": tpl.wa_template_name,
                "language": tpl.wa_language or "ar",
                "params": params,
            }
        elif not window and purpose not in ("internal", "optout_confirm"):
            return block("whatsapp_window_closed")
    if req.respect_hours:
        rules = Rules.load(db, org)
        decision = check_time(rules, now)
        if not decision.allowed:
            msg.scheduled_at = decision.until or (now + timedelta(minutes=10))
            msg.meta = {**(msg.meta or {}), "held": decision.reason}
            if wa_template:
                msg.meta["wa_template"] = wa_template
            _timeline(db, msg, contact)
            db.flush()
            return msg
    db.flush()
    out = ch.OutMessage(
        channel=req.channel,
        to=addr,
        body=body,
        subject=subject,
        template=wa_template,
        audio=req.audio,
        audio_mime=req.audio_mime,
        from_name=settings.email_from_name,
        default_from_name=org.name,
        reply_to=settings.email_reply_to,
    )
    if req.channel == "email" and contact is not None and purpose not in ("internal", "optout_confirm"):
        token = unsubscribe_token(org.id, contact.id)
        base = get_settings().public_api_base
        out.unsubscribe_url = f"{base}/public/unsubscribe/{token}"
        out.unsubscribe_page = (
            f"{get_settings().app_url.rstrip('/')}/{org.locale or 'ar'}/unsubscribe/{token}"
        )
    deliver(db, org, msg, out, now)
    _timeline(db, msg, contact)
    if contact is not None and msg.status == "sent":
        contact.last_contacted_at = now
    db.flush()
    return msg


def deliver(db: Session, org: Org, msg: Message, out: ch.OutMessage, now: datetime) -> None:
    """Hand the message to the channel (fake outbox, SIM lines, or key_manager keys)."""
    msg.status = "sending"
    try:
        if ch.is_fake():
            res = ch.FAKE_OUTBOX.add(out)
        elif out.channel == "sms":
            res = _send_sms(db, out)
        elif out.channel == "whatsapp":
            res = _send_whatsapp(db, org, out)
        else:
            res = _send_keyed(db, out)
    except (ProviderError, AllProvidersFailed, MessagingError) as exc:
        msg.status = "failed"
        msg.error = _error_code(exc)
        log.info("message %s failed: %s", msg.id, msg.error)
        return
    msg.status = "sent"
    msg.sent_at = now
    msg.error = None
    msg.provider = res.provider[:32]
    msg.external_id = (res.external_id or "")[:200] or None
    msg.from_addr = (res.from_addr or "")[:320]
    if out.template:
        msg.meta = {**(msg.meta or {}), "wa_template": out.template}


def _error_code(exc: Exception) -> str:
    if isinstance(exc, MessagingError):
        return exc.code
    if isinstance(exc, AllProvidersFailed):
        return "channel_not_configured" if not exc.attempts else "all_providers_failed"
    text = str(exc)
    if "whatsapp_window_closed" in text:
        return "whatsapp_window_closed"
    return f"{getattr(exc, 'kind', 'error')}: {text}"[:300]


def qr_linked(settings: ChannelSettings) -> bool:
    """WhatsApp is linked by QR (wa-bridge) and the bridge is switched on."""
    return wa_bridge.available() and settings.whatsapp_qr_status == "connected"


def _send_whatsapp(db: Session, org: Org, out: ch.OutMessage) -> ch.SendResult:
    """The phone linked by QR first (text only), then the WhatsApp Cloud API keys."""
    settings = get_channel_settings(db)
    bridge_error: ProviderError | None = None
    if qr_linked(settings) and out.body.strip() and not out.audio:
        try:
            mid = wa_bridge.send_text(org.id, out.to, out.body)
            return ch.SendResult(
                external_id=mid or f"wa-qr-{uuid.uuid4().hex[:12]}",
                provider="whatsapp_qr",
                from_addr=settings.whatsapp_qr_phone,
            )
        except ProviderError as exc:
            bridge_error = exc
            if str(exc) == "wa_qr_not_linked":
                settings.whatsapp_qr_status = "disconnected"
            log.info("whatsapp by QR failed (%s), trying the Cloud API", exc)
    try:
        return _send_keyed(db, out)
    except AllProvidersFailed:
        if bridge_error is not None:
            raise bridge_error from None
        raise


def _send_keyed(db: Session, out: ch.OutMessage) -> ch.SendResult:
    capability = out.channel  # whatsapp | email
    km = KeyManager(db)
    order = km.provider_order(capability) or [
        p.key for p in PROVIDERS.values() if capability in p.capabilities
    ]
    box: dict = {}

    def call(provider: str, key: str, config: dict) -> CallResult:
        if provider == "whatsapp_cloud":
            res = ch.send_whatsapp_cloud(key, config, out)
        elif provider == "smtp":
            res = ch.send_email_smtp(key, config, out)
        else:
            raise ProviderError("bad_request", f"no sender for {provider}")
        box["res"] = res
        return CallResult(value=res.external_id, units=res.units, unit_type="messages")

    km.run(capability, call, operation=f"send_{capability}", providers=order)
    return box["res"]


def sms_lines(db: Session) -> list[SimLine]:
    settings = get_channel_settings(db)
    q = select(SimLine).where(SimLine.enabled.is_(True)).order_by(SimLine.created_at)
    lines = list(db.execute(q).scalars())
    if settings.sms_line_ids:
        wanted = {str(x) for x in settings.sms_line_ids}
        lines = [ln for ln in lines if str(ln.id) in wanted]
    # Online lines first, then the rest (the gateway may still deliver while the heartbeat is late).
    return sorted(lines, key=lambda ln: 0 if ln.status in ("online", "busy") else 1)


def _send_sms(db: Session, out: ch.OutMessage) -> ch.SendResult:
    lines = sms_lines(db)
    if not lines:
        raise MessagingError("no_sms_line")
    last: Exception | None = None
    for line in lines:
        try:
            return ch.send_sms_simbox(line, out)
        except ProviderError as exc:
            last = exc
            line.last_error = f"sms: {exc}"[:500]
            if not exc.retryable:
                raise
    raise last or MessagingError("no_sms_line")


def _timeline(db: Session, msg: Message, contact: Contact | None) -> None:
    if contact is None:
        return
    db.add(
        ContactEvent(
            contact_id=contact.id,
            kind="message",
            title=f"{msg.channel}:{msg.direction}",
            body=(msg.subject + "\n" if msg.subject else "") + (msg.body or "")[:1000],
            meta={
                "message_id": str(msg.id),
                "channel": msg.channel,
                "direction": msg.direction,
                "status": msg.status,
            },
        )
    )


# --------------------------------------------------------------------------- outbox (held messages)
def send_due(db: Session, org: Org, now: datetime, limit: int = 200) -> int:
    """Send messages that were held for allowed hours and are now due."""
    rows = list(
        db.execute(
            select(Message)
            .where(Message.status == "queued", Message.direction == "out", Message.scheduled_at <= now)
            .order_by(Message.scheduled_at)
            .limit(limit)
        ).scalars()
    )
    if not rows:
        return 0
    rules = Rules.load(db, org)
    if not check_time(rules, now).allowed:
        return 0
    settings = get_channel_settings(db)
    sent = 0
    for msg in rows:
        contact = db.get(Contact, msg.contact_id) if msg.contact_id else None
        if contact is not None and msg.purpose not in ("internal", "optout_confirm"):
            if contact.opted_out_at is not None or on_dnc(db, contact.phone):
                msg.status, msg.error = "blocked", "opted_out"
                continue
        out = ch.OutMessage(
            channel=msg.channel,
            to=msg.to_addr,
            body=msg.body,
            subject=msg.subject,
            template=(msg.meta or {}).get("wa_template"),
            from_name=settings.email_from_name,
            default_from_name=org.name,
            reply_to=settings.email_reply_to,
        )
        if msg.channel == "email" and contact is not None:
            token = unsubscribe_token(org.id, contact.id)
            out.unsubscribe_url = f"{get_settings().public_api_base}/public/unsubscribe/{token}"
            out.unsubscribe_page = (
                f"{get_settings().app_url.rstrip('/')}/{org.locale or 'ar'}/unsubscribe/{token}"
            )
        deliver(db, org, msg, out, now)
        sent += msg.status == "sent"
    db.flush()
    return sent


# --------------------------------------------------------------------------- inbound
def find_or_create_contact(db: Session, channel: str, from_addr: str, name: str = "") -> Contact | None:
    if channel == "email":
        addr = from_addr.strip().lower()
        contact = db.execute(select(Contact).where(Contact.email == addr)).scalar_one_or_none()
        if contact is None and EMAIL_RE.match(addr):
            contact = Contact(email=addr, full_name=name[:200], source=f"inbound_{channel}")
            db.add(contact)
            db.flush()
        return contact
    phone = normalize_phone(from_addr, get_settings().default_country)
    if not phone:
        return None
    contact = db.execute(select(Contact).where(Contact.phone == phone)).scalar_one_or_none()
    if contact is None:
        contact = Contact(phone=phone, full_name=name[:200], source=f"inbound_{channel}")
        db.add(contact)
        db.flush()
        db.add(ContactEvent(contact_id=contact.id, kind="created", title=f"inbound_{channel}"))
    elif name and not contact.full_name:
        contact.full_name = name[:200]
    return contact


def receive(
    db: Session,
    org: Org,
    *,
    channel: str,
    from_addr: str,
    body: str,
    external_id: str | None = None,
    name: str = "",
    to_addr: str = "",
    provider: str = "",
    media_type: str | None = None,
    now: datetime | None = None,
) -> Message | None:
    """Store an inbound message, handle opt-out keywords, and fire `message_received` automations."""
    now = now or clock.now()
    if external_id:
        dup = db.execute(
            select(Message.id).where(Message.external_id == external_id, Message.direction == "in")
        ).first()
        if dup:
            return None
    contact = find_or_create_contact(db, channel, from_addr, name)
    msg = Message(
        contact_id=contact.id if contact else None,
        channel=channel,
        direction="in",
        status="received",
        purpose="reply",
        provider=provider[:32],
        from_addr=from_addr[:320],
        to_addr=to_addr[:320],
        body=(body or "")[:20000],
        external_id=(external_id or "")[:200] or None,
        media_type=media_type,
        sent_by="customer",
        sent_at=now,
    )
    db.add(msg)
    db.flush()
    _timeline(db, msg, contact)
    if contact is None:
        return msg
    settings = get_channel_settings(db)
    if is_opt_out(body):
        already = contact.opted_out_at is not None
        opt_out_contact(db, contact, source=f"{channel}_keyword", reason=body[:200], now=now, by="customer")
        msg.meta = {"opt_out": True}
        if settings.auto_reply_opt_out and not already:
            lang = (
                "en"
                if re.search(r"[a-zA-Z]", body or "") and not re.search(r"[\u0600-\u06FF]", body)
                else "ar"
            )
            send(
                db,
                org,
                SendRequest(
                    channel=channel, contact=contact, body=CONFIRM_TEXT[lang], purpose="optout_confirm"
                ),
                now,
            )
        return msg
    from app.automations.engine import emit  # local import: automations import messaging

    emit(db, org, "message_received", contact.id, {"channel": channel, "text": body[:500]}, now=now)
    if channel == "whatsapp":
        # Social module: AI auto-reply on WhatsApp when the company switched it on (default OFF).
        from app.social.engine import on_whatsapp_inbound

        try:
            with db.begin_nested():
                on_whatsapp_inbound(db, org, msg, now)
        except Exception:  # noqa: BLE001 - an auto-reply problem must never lose the inbound message
            logging.getLogger("nida.social").exception("whatsapp auto-reply failed")
    return msg


def update_status(
    db: Session, external_id: str, status: str, error: str | None = None, now: datetime | None = None
) -> bool:
    """Delivery receipts (WhatsApp statuses). Status only moves forward."""
    rank = {"queued": 0, "sending": 1, "sent": 2, "delivered": 3, "read": 4, "failed": 5}
    msg = db.execute(
        select(Message).where(Message.external_id == external_id, Message.direction == "out")
    ).scalar_one_or_none()
    if msg is None or status not in rank:
        return False
    if status == "failed" or rank[status] > rank.get(msg.status, 0):
        msg.status = status
        if error:
            msg.error = error[:300]
    return True


def decrypt_secret(value: str) -> str:
    return decrypt(value) if value else ""
