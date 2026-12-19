"""Opt-out keywords (Arabic + English) and the cross-channel opt-out itself.

A reply that *is* an opt-out keyword ("STOP", "إيقاف", "الغاء الاشتراك"...), or a short message that
contains one, stops every channel at once: the contact is marked opted out, the phone goes on the
Do-Not-Call list (calls too) and everything queued for them is canceled. CST asks for this within
24 hours; we do it instantly.
"""

import re
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.compliance.callbacks import detect_opt_out, normalize
from app.compliance.engine import apply_opt_out, cancel_pending_for_contact
from app.models import AutomationRun, Contact, ContactEvent, Message

# Normalised (lower-case, Arabic letters unified by `normalize`) keywords.
KEYWORDS_EN = {
    "stop",
    "stopall",
    "stop all",
    "unsubscribe",
    "cancel",
    "end",
    "quit",
    "opt out",
    "optout",
    "remove",
    "remove me",
    "no more",
}
KEYWORDS_AR_RAW = [
    "إيقاف",
    "ايقاف",
    "أوقف",
    "اوقف",
    "وقف",
    "توقف",
    "إلغاء",
    "الغاء",
    "الغاء الاشتراك",
    "إلغاء الاشتراك",
    "الغي الاشتراك",
    "ألغي الاشتراك",
    "لا ترسل",
    "لا ترسلوا",
    "لا تراسلني",
    "لا ترسل لي",
    "لا اريد رسائل",
    "لا أريد رسائل",
    "ازالة",
    "إزالة",
    "احذفني",
    "امسح رقمي",
    "شيل رقمي",
    "بس خلاص",
]


def _norm(text: str) -> str:
    t = normalize(text or "")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


KEYWORDS = {_norm(k) for k in KEYWORDS_EN} | {_norm(k) for k in KEYWORDS_AR_RAW}
# Inside a short message only unambiguous words count ("cancel my appointment" is not an opt-out).
_STRONG_RAW = ["stop", "stopall", "unsubscribe", "opt out", "optout", "إيقاف", "ايقاف"]
_STRONG_RAW += ["الغاء الاشتراك", "إلغاء الاشتراك", "لا ترسل", "لا ترسلوا", "احذفني"]
STRONG = {_norm(k) for k in _STRONG_RAW}


def is_opt_out(text: str) -> bool:
    """True for a keyword reply ("STOP", "إيقاف ") or a short message containing one, or a clear
    "don't contact me" sentence (same detector as calls)."""
    t = _norm(text)
    if not t:
        return False
    if t in KEYWORDS:
        return True
    words = t.split()
    if len(words) <= 4:
        joined = f" {t} "
        if any(f" {k} " in joined for k in STRONG):
            return True
    return detect_opt_out(text)


def opt_out_contact(
    db: Session, contact: Contact, *, source: str, reason: str, now: datetime, by: str
) -> None:
    """Stop every channel for this contact (idempotent)."""
    if contact.opted_out_at is None:
        contact.opted_out_at = now
    if contact.phone:
        apply_opt_out(db, contact.phone, source=source, reason=reason, by=by)
    else:
        cancel_pending_for_contact(db, contact.id, "opt_out")
        db.add(
            ContactEvent(
                contact_id=contact.id, kind="dnc_added", title=source, body=reason[:2000], meta={"by": by}
            )
        )
    # Nothing promotional still waiting goes out.
    db.execute(
        update(Message)
        .where(Message.contact_id == contact.id, Message.status == "queued", Message.direction == "out")
        .values(status="blocked", error="opted_out")
    )
    db.execute(
        update(AutomationRun)
        .where(AutomationRun.contact_id == contact.id, AutomationRun.status == "waiting")
        .values(status="canceled", error="opted_out")
    )
    db.flush()


CONFIRM_TEXT = {
    "ar": "تم إيقاف رسائلنا ومكالماتنا لك. نعتذر عن الإزعاج.",
    "en": "You have been unsubscribed. We will not message or call you again.",
}
