"""Transactional email for the platform itself (verify email, receipts).

This is NOT the customer-messaging channel (that lives in the messaging module, Phase 3).
Pick the backend with MAILER=console|smtp|fake. `fake` keeps messages in memory for tests.
"""

import logging
import threading
from dataclasses import dataclass, field
from email.message import EmailMessage
from html import escape

from app.config import get_settings

log = logging.getLogger("nida.mailer")


@dataclass
class Mail:
    to: str
    subject: str
    text: str
    html: str = ""
    meta: dict = field(default_factory=dict)


class Mailer:
    def send(self, mail: Mail) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class ConsoleMailer(Mailer):
    """Development default: prints the email (with its link) to the API log."""

    def send(self, mail: Mail) -> None:
        log.warning("EMAIL to=%s subject=%s\n%s", mail.to, mail.subject, mail.text)


class FakeMailer(Mailer):
    """Tests: remembers every email instead of sending it."""

    def __init__(self) -> None:
        self.outbox: list[Mail] = []
        self._lock = threading.Lock()

    def send(self, mail: Mail) -> None:
        with self._lock:
            self.outbox.append(mail)

    def clear(self) -> None:
        with self._lock:
            self.outbox.clear()


class SmtpMailer(Mailer):
    """Platform mail (SMTP_* settings). Port 465 uses implicit SSL, other ports STARTTLS
    (or plain when SMTP_STARTTLS=false), through the same helper as customer email."""

    def send(self, mail: Mail) -> None:
        from app.messaging import smtp as smtp_mod

        s = get_settings()
        msg = EmailMessage()
        msg["From"] = s.smtp_from
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg.set_content(mail.text)
        if mail.html:
            msg.add_alternative(mail.html, subtype="html")
        port = int(s.smtp_port)
        security = "ssl" if port == 465 else ("starttls" if s.smtp_starttls else "none")
        cfg = smtp_mod.SmtpConfig(
            host=s.smtp_host,
            port=port,
            security=security,
            username=s.smtp_user,
            password=s.smtp_password,
            from_address=s.smtp_from,
        )
        with smtp_mod.session(cfg, timeout=15) as smtp:
            smtp.send_message(msg)


_fake = FakeMailer()


def get_mailer() -> Mailer:
    kind = get_settings().mailer
    if kind == "fake":
        return _fake
    if kind == "smtp":
        return SmtpMailer()
    return ConsoleMailer()


def fake_outbox() -> FakeMailer:
    return _fake


def send_safely(mail: Mail) -> bool:
    """Never let an email failure break sign-up; the user can press "resend"."""
    try:
        get_mailer().send(mail)
        return True
    except Exception:  # noqa: BLE001 - any transport error
        log.exception("email to %s failed", mail.to)
        return False


# --- templates (ar + en, simple and readable on phones) -------------------------------------------

_T = {
    "verify": {
        "ar": (
            "أكّد بريدك الإلكتروني في {brand}",
            "مرحبًا {name}،\n\nشكرًا لتسجيلك في {brand}. اضغط الرابط لتأكيد بريدك:\n{link}\n\n"
            "ينتهي الرابط خلال {hours} ساعة. إذا لم تسجّل أنت، تجاهل هذه الرسالة.",
            "تأكيد البريد",
        ),
        "en": (
            "Confirm your email for {brand}",
            "Hi {name},\n\nThanks for signing up to {brand}. Open this link to confirm your email:\n"
            "{link}\n\n"
            "The link expires in {hours} hours. If you didn't sign up, ignore this email.",
            "Confirm email",
        ),
    },
    "renewal": {
        "ar": (
            "فاتورة تجديد اشتراكك في {brand}",
            "مرحبًا {name}،\n\nاشتراكك في باقة {plan} ينتهي في {date}. فاتورة الفترة القادمة جاهزة "
            "بمبلغ {amount} ر.س شاملة الضريبة. ادفعها من الرابط:\n{link}\n\n"
            "إذا لم تدفع قبل نهاية الفترة يتوقف الاتصال الآلي حتى يتم الدفع.",
            "دفع الفاتورة",
        ),
        "en": (
            "Your {brand} renewal invoice",
            "Hi {name},\n\nYour {plan} plan ends on {date}. The invoice for the next period is ready: "
            "{amount} SAR including VAT. Pay it here:\n{link}\n\n"
            "If it isn't paid before the period ends, AI calling pauses until it is.",
            "Pay invoice",
        ),
    },
}


def render(kind: str, locale: str, link: str, **values) -> tuple[str, str, str]:
    """Return (subject, text, html) for a template."""
    subject, body, button = _T[kind]["ar" if locale == "ar" else "en"]
    values = {"brand": get_settings().brand_name, "link": link, **values}
    text = body.format(**values)
    direction = "rtl" if locale == "ar" else "ltr"
    paragraphs = "".join(
        f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in text.split("\n\n") if link not in p
    )
    html = (
        f'<div dir="{direction}" style="font-family:-apple-system,Segoe UI,Tahoma,sans-serif;'
        f'max-width:520px;margin:auto;padding:24px;color:#0f172a;line-height:1.7">'
        f"{paragraphs}"
        f'<p><a href="{escape(link, quote=True)}" style="display:inline-block;background:#0b63ce;color:#fff;'
        f'padding:12px 22px;border-radius:12px;text-decoration:none">{escape(button)}</a></p>'
        f'<p style="color:#5b6475;font-size:13px">{escape(link)}</p></div>'
    )
    return subject.format(**values), text, html
