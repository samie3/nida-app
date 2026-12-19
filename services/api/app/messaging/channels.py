"""The Channel interface and its adapters: SMS (SIM Box), email (SMTP), WhatsApp (Cloud API).

Every adapter takes an `OutMessage` and returns a `SendResult` or raises `ProviderError`, so the
service can rotate keys / lines and fall back. With MESSAGING_TRANSPORT=fake every channel goes to
`FAKE_OUTBOX` instead (tests, demos without accounts).

* SMS   -> the SIM Box SMS gateway (`services/simbox/sms_gateway.py`, HTTP + X-Internal-Token), which
           runs chan_quectel's `quectel sms <device> <number> <text>`. Lines are tried in order.
* Email -> SMTP with the key_manager key (password) of provider `smtp`; adds RFC 8058 one-click
           `List-Unsubscribe` headers for anything sent to a contact.
* WhatsApp -> Meta Graph API `/{phone_number_id}/messages` with the key_manager key (access token)
           of provider `whatsapp_cloud`: free text inside the 24-hour window, approved templates
           outside it, audio (voice notes) by uploaded media id.
"""

import json
import smtplib
import ssl
import threading
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape

import httpx

from app.config import get_settings
from app.key_manager.errors import ProviderError

GRAPH = "https://graph.facebook.com/v21.0"


@dataclass
class OutMessage:
    channel: str
    to: str
    body: str = ""
    subject: str = ""
    # WhatsApp approved template: {"name": ..., "language": "ar", "params": ["..."]}
    template: dict | None = None
    # Audio voice note (WhatsApp): bytes + mime type, uploaded first.
    audio: bytes | None = None
    audio_mime: str = "audio/mpeg"
    from_name: str = ""
    reply_to: str = ""
    unsubscribe_url: str = ""  # one-click URL (List-Unsubscribe-Post)
    unsubscribe_page: str = ""  # human page linked in the email footer
    meta: dict = field(default_factory=dict)


@dataclass
class SendResult:
    external_id: str
    provider: str
    from_addr: str = ""
    units: float = 1


# --------------------------------------------------------------------------- fake (tests / demos)
class FakeOutbox:
    def __init__(self) -> None:
        self.items: list[OutMessage] = []
        self.fail_next: list[ProviderError] = []
        self._lock = threading.Lock()

    def add(self, msg: OutMessage) -> SendResult:
        with self._lock:
            if self.fail_next:
                raise self.fail_next.pop(0)
            self.items.append(msg)
        return SendResult(external_id=f"fake-{uuid.uuid4().hex[:12]}", provider="fake", from_addr="fake")

    def clear(self) -> None:
        with self._lock:
            self.items.clear()
            self.fail_next.clear()

    def last(self, channel: str | None = None) -> OutMessage | None:
        for m in reversed(self.items):
            if channel is None or m.channel == channel:
                return m
        return None


FAKE_OUTBOX = FakeOutbox()


def is_fake() -> bool:
    return get_settings().messaging_transport == "fake"


# --------------------------------------------------------------------------- SMS via SIM Box
def send_sms_simbox(line, msg: OutMessage, client: httpx.Client | None = None) -> SendResult:
    """POST the SMS to the SIM Box gateway of the line's box."""
    s = get_settings()
    url = s.simbox_sms_url.replace("{box}", line.box).rstrip("/") + "/sms/send"
    payload = {"box": line.box, "device": line.device, "to": msg.to, "text": msg.body}
    own = client is None
    client = client or httpx.Client(timeout=15, trust_env=False)
    try:
        r = client.post(url, json=payload, headers={"X-Internal-Token": s.internal_api_token})
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "sim box did not answer") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("server", f"sim box unreachable: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()
    if r.status_code >= 400:
        raise ProviderError.from_status(r.status_code, f"sim box HTTP {r.status_code}: {r.text[:200]}")
    data = r.json() if r.content else {}
    return SendResult(
        external_id=str(data.get("id") or f"sms-{uuid.uuid4().hex[:12]}"),
        provider="simbox",
        from_addr=line.phone_number or line.device,
        units=max(1, int(data.get("parts") or 1)),
    )


def sms_parts(text: str) -> int:
    """How many SMS segments a text needs (GSM-7: 160/153, Arabic UCS-2: 70/67)."""
    ucs2 = any(ord(ch) > 127 for ch in text)
    single, multi = (70, 67) if ucs2 else (160, 153)
    n = len(text)
    return 1 if n <= single else -(-n // multi)


# --------------------------------------------------------------------------- email via SMTP
def build_email(msg: OutMessage, from_addr: str) -> EmailMessage:
    em = EmailMessage()
    em["From"] = formataddr((msg.from_name, from_addr)) if msg.from_name else from_addr
    em["To"] = msg.to
    em["Subject"] = msg.subject or "(no subject)"
    em["Message-ID"] = make_msgid(domain=from_addr.split("@")[-1] or "nida.local")
    if msg.reply_to:
        em["Reply-To"] = msg.reply_to
    text = msg.body
    html_body = "<br>".join(escape(line) for line in msg.body.splitlines())
    if msg.unsubscribe_url:
        # RFC 8058 one-click unsubscribe (Gmail / Yahoo bulk-sender rules) + a visible link.
        em["List-Unsubscribe"] = f"<{msg.unsubscribe_url}>"
        em["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        page = msg.unsubscribe_page or msg.unsubscribe_url
        text += f"\n\n--\nإلغاء الاشتراك / Unsubscribe: {page}"
        html_body += (
            f'<hr style="border:none;border-top:1px solid #ddd;margin:24px 0 8px">'
            f'<p style="font-size:12px;color:#888"><a href="{escape(page)}">'
            "إلغاء الاشتراك / Unsubscribe</a></p>"
        )
    em.set_content(text)
    em.add_alternative(
        f'<div dir="auto" style="font-family:system-ui,sans-serif">{html_body}</div>', subtype="html"
    )
    return em


def send_email_smtp(key: str, config: dict, msg: OutMessage) -> SendResult:
    host = (config.get("host") or "").strip()
    if not host:
        raise ProviderError("bad_request", "SMTP host is missing")
    port = int(config.get("port") or 587)
    user = (config.get("username") or config.get("from_address") or "").strip()
    from_addr = (config.get("from_address") or user).strip()
    security = (config.get("security") or ("ssl" if port == 465 else "starttls")).lower()
    em = build_email(msg, from_addr)
    try:
        ctx = ssl.create_default_context()
        if security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            if security == "starttls":
                server.starttls(context=ctx)
            if user and key:
                server.login(user, key)
            server.send_message(em)
    except smtplib.SMTPAuthenticationError as exc:
        raise ProviderError("auth", "SMTP login refused") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise ProviderError("bad_request", "recipient refused") from exc
    except (TimeoutError, OSError, smtplib.SMTPException) as exc:
        raise ProviderError("server", f"SMTP error: {type(exc).__name__}") from exc
    return SendResult(external_id=str(em["Message-ID"]), provider="smtp", from_addr=from_addr)


# --------------------------------------------------------------------------- WhatsApp Cloud API
def _wa_check(r: httpx.Response) -> dict:
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
        except ValueError:
            err = {}
        code = err.get("code")
        text = f"WhatsApp {r.status_code}: {err.get('message', '')}"[:300]
        if code == 131047:  # re-engagement message: the 24-hour window is closed
            raise ProviderError("bad_request", "whatsapp_window_closed")
        if code in (190, 10, 200) or r.status_code in (401, 403):
            raise ProviderError("auth", text)
        raise ProviderError.from_status(r.status_code, text)
    return r.json()


def whatsapp_payload(msg: OutMessage, media_id: str | None = None) -> dict:
    to = msg.to.lstrip("+")
    base = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
    if media_id:
        return {**base, "type": "audio", "audio": {"id": media_id}}
    if msg.template:
        params = [{"type": "text", "text": str(p)[:1000]} for p in msg.template.get("params", [])]
        tpl: dict = {"name": msg.template["name"], "language": {"code": msg.template.get("language") or "ar"}}
        if params:
            tpl["components"] = [{"type": "body", "parameters": params}]
        return {**base, "type": "template", "template": tpl}
    return {**base, "type": "text", "text": {"preview_url": True, "body": msg.body[:4096]}}


def send_whatsapp_cloud(
    key: str, config: dict, msg: OutMessage, client: httpx.Client | None = None
) -> SendResult:
    phone_id = (config.get("phone_number_id") or "").strip()
    if not phone_id or not phone_id.isdigit():
        raise ProviderError("bad_request", "WhatsApp phone_number_id is missing")
    headers = {"Authorization": f"Bearer {key}"}
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        media_id = None
        if msg.audio:
            up = client.post(
                f"{GRAPH}/{phone_id}/media",
                headers=headers,
                data={"messaging_product": "whatsapp", "type": msg.audio_mime},
                files={"file": ("voice-note", msg.audio, msg.audio_mime)},
            )
            media_id = _wa_check(up).get("id")
        r = client.post(f"{GRAPH}/{phone_id}/messages", headers=headers, json=whatsapp_payload(msg, media_id))
        data = _wa_check(r)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "WhatsApp timed out") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("server", f"WhatsApp unreachable: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()
    ids = data.get("messages") or [{}]
    return SendResult(external_id=str(ids[0].get("id") or ""), provider="whatsapp_cloud", from_addr=phone_id)


# --------------------------------------------------------------------------- key tests (Integrations)
def test_whatsapp_key(client: httpx.Client, key: str, config: dict) -> None:
    phone_id = (config or {}).get("phone_number_id", "").strip()
    if not phone_id.isdigit():
        raise ProviderError("bad_request", "Enter the WhatsApp phone number ID")
    _wa_check(client.get(f"{GRAPH}/{phone_id}", headers={"Authorization": f"Bearer {key}"}))


def test_smtp_key(client: httpx.Client, key: str, config: dict) -> None:  # noqa: ARG001
    config = config or {}
    host = (config.get("host") or "").strip()
    if not host:
        raise ProviderError("bad_request", "Enter the SMTP host")
    port = int(config.get("port") or 587)
    user = (config.get("username") or config.get("from_address") or "").strip()
    security = (config.get("security") or ("ssl" if port == 465 else "starttls")).lower()
    try:
        ctx = ssl.create_default_context()
        server = (
            smtplib.SMTP_SSL(host, port, timeout=15, context=ctx)
            if security == "ssl"
            else smtplib.SMTP(host, port, timeout=15)
        )
        with server:
            if security == "starttls":
                server.starttls(context=ctx)
            if user and key:
                server.login(user, key)
    except smtplib.SMTPAuthenticationError as exc:
        raise ProviderError("auth", "SMTP login refused") from exc
    except (TimeoutError, OSError, smtplib.SMTPException) as exc:
        raise ProviderError("server", f"SMTP error: {type(exc).__name__}") from exc


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
