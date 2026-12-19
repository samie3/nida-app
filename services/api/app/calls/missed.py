"""3.10 Missed inbound call -> the AI calls back within about a minute.

When an inbound call ends without a real conversation (the audio never connected, the AI could not
answer, the caller hung up before anything was said, or the line does not take inbound calls), a
callback is queued with `source="missed_call"`, due now. The dialer places callbacks first on its
next tick (every ~10 s), so the AI rings back within a minute while every call rule still applies:

* the dialer's time gate: Stop All, allowed hours and days, prayer pause (the callback waits for the
  next allowed moment instead of calling outside the rules),
* free lines only: enabled, online, not resting, under the SIM's daily cap,
* Do-Not-Call and a revoked call consent (checked here and again when the dialer places it),
* one missed-call callback per number per window (`missed_call_window_minutes`, default 60) and
  never while another callback for that person is already waiting,
* the company switch on the Phones screen (`missed_call_callback`, on by default).
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compliance.engine import on_dnc
from app.models import Call, Callback, Consent, Contact

log = logging.getLogger("nida.missed")

SOURCE = "missed_call"
# End reasons that mean "we decided not to talk", not "we missed them".
NOT_MISSED_REASONS = {"stopped", "stop_all", "dnc", "blocked", "opt_out"}
SHORT_CALL_SECONDS = 4

REASON_TEXT = {
    "ar": "مكالمتك الفائتة لنا",
    "en": "your missed call to us",
}


def is_missed(call: Call) -> bool:
    if call.direction != "in":
        return False
    if (call.end_reason or "") in NOT_MISSED_REASONS:
        return False
    if call.status in ("no_answer", "busy", "failed"):
        return True
    if call.status == "canceled":
        return True
    if call.status == "completed":
        if call.end_reason in ("no_agent", "handler_error", "audio_never_connected"):
            return True
        said = [t for t in (call.transcript or []) if isinstance(t, dict) and t.get("role") == "customer"]
        # Answered but the caller was gone before anything was said (a second or two of line noise).
        return (
            not said and (call.duration_seconds or 0) <= SHORT_CALL_SECONDS and call.hangup_by == "customer"
        )
    return False


def consent_revoked(db: Session, contact_id) -> bool:
    latest = db.execute(
        select(Consent.status)
        .where(Consent.contact_id == contact_id, Consent.channel.in_(("all", "call")))
        .order_by(Consent.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return latest == "revoked"


def schedule_callback(db: Session, call: Call, now: datetime) -> Callback | None:
    """Queue the call-back for a missed inbound call (idempotent; returns None when not allowed)."""
    from app.calls.alerts import get_phone_settings

    if not is_missed(call) or call.contact_id is None:
        return None
    settings = get_phone_settings(db)
    if not settings.missed_call_callback:
        return None
    contact = db.get(Contact, call.contact_id)
    if contact is None or not contact.phone or contact.opted_out_at is not None:
        return None
    if on_dnc(db, contact.phone) or consent_revoked(db, contact.id):
        return None
    window = timedelta(minutes=max(1, settings.missed_call_window_minutes or 60))
    waiting = db.execute(
        select(Callback.id).where(
            Callback.contact_id == contact.id, Callback.status.in_(("pending", "calling"))
        )
    ).first()
    if waiting:
        return None  # someone is already going to call them
    recent = db.execute(
        select(Callback.id).where(
            Callback.contact_id == contact.id,
            Callback.source == SOURCE,
            Callback.due_at >= now - window,
        )
    ).first()
    if recent:
        return None  # one missed-call callback per number per window
    if _answered_since_missed(db, contact.id, call, now):
        return None
    cb = Callback(
        contact_id=contact.id,
        call_id=call.id,
        due_at=now,
        requested_text="",
        status="pending",
        source=SOURCE,
        note=SOURCE,
    )
    db.add(cb)
    db.flush()
    log.info("missed inbound call %s: callback %s queued", call.id, cb.id)
    return cb


def _answered_since_missed(db: Session, contact_id, call: Call, now: datetime) -> bool:
    """They already got through on another call (e.g. called again and the AI answered)."""
    started = call.started_at or call.ended_at or now
    return (
        db.execute(
            select(Call.id).where(
                Call.contact_id == contact_id,
                Call.id != call.id,
                Call.status == "completed",
                Call.answered_at.is_not(None),
                Call.answered_at >= started,
            )
        ).first()
        is not None
    )


def reason_text(locale: str | None) -> str:
    return REASON_TEXT["ar" if (locale or "ar") == "ar" else "en"]
