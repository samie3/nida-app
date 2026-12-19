"""Call state changes reported by the voice-worker, and what they mean for leads and callbacks."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Call, Callback, Campaign, CampaignLead, Contact, ContactEvent, Org

log = logging.getLogger("nida.calls")

ENDED = ("completed", "no_answer", "busy", "voicemail", "failed", "canceled")
NOT_REACHED = ("no_answer", "busy", "failed")

# Allowed forward moves; anything else is ignored (events can arrive late or twice).
_ORDER = {"queued": 0, "dialing": 1, "ringing": 2, "in_progress": 3}


def advance(call: Call, status: str, now: datetime) -> bool:
    """Move a live call forward (dialing -> ringing -> in_progress). Returns True if it changed."""
    if call.status in ENDED or status not in _ORDER:
        return False
    if _ORDER[status] <= _ORDER.get(call.status, 0):
        return False
    call.status = status
    if status == "dialing" and not call.started_at:
        call.started_at = now
    if status == "in_progress":
        call.answered_at = now
    return True


def finish_call(
    db: Session,
    call: Call,
    *,
    status: str,
    end_reason: str,
    hangup_by: str | None,
    now: datetime,
    duration: int | None = None,
) -> None:
    """End a call once (idempotent) and update its lead / callback / contact."""
    if call.status in ENDED:
        return
    if status not in ENDED:
        status = "failed"
    call.status = status
    call.end_reason = end_reason
    call.hangup_by = hangup_by
    call.ended_at = now
    if duration is not None:
        call.duration_seconds = max(0, int(duration))
    elif call.answered_at:
        call.duration_seconds = int((now - call.answered_at).total_seconds())
    answered = status == "completed" and call.answered_at is not None
    call.ai_status = "pending" if answered else "none"
    if status == "voicemail":  # 1.8: the voice-worker detected an answering machine
        call.outcome = call.outcome or "voicemail"

    if call.contact_id:
        contact = db.get(Contact, call.contact_id)
        if contact and answered:
            contact.last_contacted_at = now
        db.add(
            ContactEvent(
                contact_id=call.contact_id,
                kind="call",
                title=f"{call.direction}:{status}",
                meta={"call_id": str(call.id), "by": "ai", "duration": call.duration_seconds},
            )
        )

    if call.callback_id:
        cb = db.get(Callback, call.callback_id)
        if cb:
            if answered or status == "voicemail":
                cb.status = "done"
            elif cb.source == "missed_call":  # 3.10: one call-back per missed call, no retries
                cb.status = "canceled"
                cb.note = (cb.note + " not_reached").strip()
            else:  # not reached: try again later, once
                cb.status, cb.due_at = "pending", now + timedelta(minutes=30)
                cb.note = (cb.note + " retry").strip() if "retry" not in cb.note else cb.note
                if cb.note.count("retry") > 1:
                    cb.status = "canceled"

    if call.contact_id and status in ("no_answer", "busy"):
        from app.automations.engine import emit  # Phase 3 automations ("no answer -> SMS")

        emit(
            db,
            None,
            "no_answer",
            call.contact_id,
            {"call_id": str(call.id), "status": status},
            dedupe=f"call:{call.id}",
            now=now,
        )

    lead = db.get(CampaignLead, call.campaign_lead_id) if call.campaign_lead_id else None
    if lead is None and call.campaign_id and call.contact_id:
        lead = db.execute(
            select(CampaignLead).where(
                CampaignLead.campaign_id == call.campaign_id, CampaignLead.contact_id == call.contact_id
            )
        ).scalar_one_or_none()
    if lead is not None and lead.status in ("calling", "callback", "pending"):
        camp = db.get(Campaign, lead.campaign_id)
        _update_lead(lead, camp, call, status, now)

    if call.direction == "in":  # 3.10: a missed inbound call -> the AI calls back
        from app.calls.missed import schedule_callback

        try:
            with db.begin_nested():
                schedule_callback(db, call, now)
        except Exception:  # noqa: BLE001 - a call-back problem must never lose the call's own update
            log.exception("missed-call callback failed for %s", call.id)


def _update_lead(lead: CampaignLead, camp: Campaign | None, call: Call, status: str, now: datetime) -> None:
    lead.last_outcome = status if status != "completed" else (call.outcome or "answered")
    lead.last_call_id = call.id
    if call.callback_id and lead.status == "callback" and status not in NOT_REACHED:
        lead.status = "done"
        return
    if status == "completed":
        lead.status = "done"
        return
    if status == "canceled":
        lead.status = "pending"  # Stop All / manual cancel: try again later
        lead.attempts = max(0, lead.attempts - 1)
        return
    retry = camp is not None and lead.attempts < camp.max_attempts
    if status == "voicemail":
        action = camp.voicemail_action if camp else "hangup"
        if action == "retry" and retry:
            lead.status, lead.next_attempt_at = "pending", now + timedelta(minutes=camp.retry_minutes)
        else:
            lead.status = "done"
        return
    # no_answer / busy / failed
    if status == "failed" and call.end_reason in ("dnc", "blocked"):
        lead.status, lead.block_reason = "blocked", call.end_reason
    elif (camp is None or camp.no_answer_action == "retry") and retry:
        lead.status, lead.next_attempt_at = "pending", now + timedelta(minutes=camp.retry_minutes)
    else:
        lead.status = "failed"


def org_of(db: Session, call: Call) -> Org:
    return db.get(Org, call.org_id)
