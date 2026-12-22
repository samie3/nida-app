"""Service-to-service endpoints for the jobs worker, the voice-worker and the SIM Box reporter.

Protected by the shared token (`INTERNAL_API_TOKEN`, header `X-Internal-Token`). Never exposed to the
browser: the web proxy only forwards to public routes, and production keeps the API port private.
Every endpoint looks up the org that owns the row first, then works on a tenant-scoped session.
"""

import os
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import clock
from app.calls import recordings
from app.calls.after_call import memory_for_call, process_pending
from app.calls.dialer import run_tick
from app.calls.lifecycle import ENDED, advance, finish_call
from app.compliance.engine import (
    Rules,
    agent_flags,
    apply_opt_out,
    check_contact,
    check_time,
    get_settings,
)
from app.config import get_settings as app_settings
from app.db import SessionLocal
from app.key_manager import KeyManager
from app.models import (
    Agent,
    BusinessProfile,
    Call,
    Campaign,
    Contact,
    ContactEvent,
    Org,
    PipelineStage,
    SimLine,
    TeamMember,
)
from app.routers.internal import require_internal
from app.services import agent_prompt
from app.services.phone import normalize_phone
from app.tenancy import scope_session

router = APIRouter(
    prefix="/internal", tags=["internal"], include_in_schema=False, dependencies=[Depends(require_internal)]
)


def _now() -> datetime:
    return clock.now()


def _call_session(call_id: uuid.UUID):
    with SessionLocal() as raw:
        org_id = raw.execute(select(Call.org_id).where(Call.id == call_id)).scalar_one_or_none()
    if org_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    db = scope_session(SessionLocal(), org_id)
    return db, db.get(Org, org_id), db.get(Call, call_id)


# ---------------- background ticks ----------------
@router.post("/dialer/tick")
def dialer_tick() -> dict:
    results = run_tick()
    return {
        "orgs": len(results),
        "placed": sum(len(r.placed) for r in results),
        "failed": sum(r.failed for r in results),
        "gates": {r.org_id: r.gate for r in results if r.gate != "ok"},
    }


class WatchdogIn(BaseModel):
    # What the jobs worker saw when it probed the voice-worker (None = it did not probe).
    voice_worker: dict | None = None


@router.post("/watchdog/run")
def watchdog_run(body: WatchdogIn) -> dict:
    """3.14 self-healing watchdog (jobs worker, every minute): see app/calls/watchdog.py."""
    from app.calls import watchdog

    return watchdog.run(body.voice_worker)


@router.post("/after-call/run")
def after_call_run() -> dict:
    return process_pending()


# ---------------- call context ----------------
STATEMENTS = {
    "ar": {
        "ai_disclosure": "معك المساعد الرقمي لـ{company}.",
        "company_and_reason": "أتصل من {company} بخصوص {reason}.",
        "recording_notice": "للعلم، هذه المكالمة مسجلة لضمان الجودة.",
        "opt_out_ack": "أبشر، لن نتصل بك مرة أخرى. شكراً لوقتك.",
    },
    "en": {
        "ai_disclosure": "This is the digital assistant of {company}.",
        "company_and_reason": "I'm calling from {company} about {reason}.",
        "recording_notice": "Just so you know, this call is recorded for quality.",
        "opt_out_ack": "Of course, we won't call you again. Thank you for your time.",
    },
}


def build_context(db, org: Org, call: Call) -> dict:
    contact = db.get(Contact, call.contact_id) if call.contact_id else None
    camp = db.get(Campaign, call.campaign_id) if call.campaign_id else None
    profile = db.execute(select(BusinessProfile)).scalar_one_or_none()
    company = (profile.name if profile else "") or org.name
    flags = dict(call.flags or agent_flags(db, org, company=company, reason=camp.reason if camp else ""))
    # Recording can be switched off after the call was queued: never announce a recording we won't keep.
    rules = get_settings(db)
    if not rules.recording_enabled:
        flags["recording_enabled"] = flags["recording_notice"] = False
    flags["recording_stereo"] = bool(rules.recording_stereo)
    transfer_to = db.execute(
        select(TeamMember.id, TeamMember.name)
        .where(TeamMember.accepts_transfers.is_(True), TeamMember.phone != "")
        .order_by(TeamMember.created_at)
    ).all()
    statements = {
        lang: {k: v.format(company=company, reason=flags.get("call_reason") or "") for k, v in s.items()}
        for lang, s in STATEMENTS.items()
    }
    memory = memory_for_call(db, call.contact_id)
    # Phase 4: Hijri dates, research, referral ask, voice per lead, dialect voices, A/B variant.
    smart = _smart(db, org, call)
    return {
        "agent": _call_agent(db, org, call, contact, camp, flags, statements, memory, smart),
        "call_id": str(call.id),
        "org_id": str(org.id),
        "direction": call.direction,
        "language": org.locale or "ar",
        "timezone": org.timezone,
        "agent_id": str(call.agent_id) if call.agent_id else None,
        "remote_number": call.remote_number,
        "company": company,
        "contact": (
            {
                "id": str(contact.id),
                "name": contact.full_name,
                "phone": contact.phone,
                "city": contact.city,
                "known": True,
            }
            if contact
            else {"known": False}
        ),
        "campaign": (
            {"id": str(camp.id), "name": camp.name, "purpose": camp.purpose, "reason": camp.reason}
            if camp
            else None
        ),
        "flags": flags,
        "statements": statements,
        "memory": memory,
        "transfer_targets": [{"id": str(i), "name": n} for i, n in transfer_to],
        # The agent must wait for the other side to speak first on outbound calls ("ألو").
        "wait_for_greeting": call.direction == "out",
        "smart": smart,
        # 1.8 answering-machine detection on outbound calls, and what to do when one answers.
        "voicemail": _voicemail(db, org, call, camp, flags, statements),
        "call_intelligence": _call_intelligence_settings(db, org.id),
    }


VOICEMAIL_CLOSE = {
    "ar": "حاولنا التواصل معك، وبنعاود الاتصال في وقت ثاني إن شاء الله. شكراً لك.",
    "en": "We tried to reach you and will call again another time. Thank you.",
}


def _voicemail(db, org: Org, call: Call, camp, flags: dict, statements: dict) -> dict:
    """Detection on/off (feature flag `voicemail_detection`, on by default), the campaign's action
    (retry = hang up and try later, hangup, message = leave a short message then hang up) and the
    message itself: the campaign's text, or who is calling and why (compliance) + "we'll call again"."""
    from app.compliance.engine import flag

    lang = "ar" if (org.locale or "ar") == "ar" else "en"
    st = statements.get(lang) or {}
    parts = []
    if flags.get("ai_disclosure"):
        parts.append(st.get("ai_disclosure", ""))
    custom = (camp.voicemail_message or "").strip() if camp is not None else ""
    if custom:
        parts.append(custom)
    else:
        if flags.get("call_reason"):
            parts.append(st.get("company_and_reason", ""))
        parts.append(VOICEMAIL_CLOSE[lang])
    return {
        "detect": call.direction == "out" and flag(db, "voicemail_detection", True),
        "action": (camp.voicemail_action if camp is not None else "hangup") or "hangup",
        "message": " ".join(p.strip() for p in parts if p and p.strip())[:600],
        "language": lang,
    }


def _smart(db, org: Org, call: Call) -> dict:
    from app.smart.context import smart_context

    try:
        with db.begin_nested():
            return smart_context(db, org, call)
    except Exception:  # noqa: BLE001 - a smart upgrade must never block a call
        return {}


def _call_agent(
    db, org: Org, call: Call, contact, camp, flags: dict, statements: dict, memory, smart: dict | None = None
) -> dict | None:
    """The compiled AI agent for this phone call (the voice-worker runs it as the "agent" handler).

    The call's own agent (campaign or line), else the company's first active agent. None = no agent yet.
    Phase 4 upgrades (`smart`, from `smart_context`) are applied on top: the A/B variant's pinned
    version, the prompt addendum (Hijri, research, referral, dialect), voice per lead and dialect voices.
    """
    from app.smart.context import apply_smart, variant_agent

    agent = db.get(Agent, call.agent_id) if call.agent_id else None
    if agent is None or not agent.is_active:
        agent = (
            db.execute(select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.created_at))
            .scalars()
            .first()
        )
    if agent is None:
        return None
    agent = variant_agent(db, agent, smart)
    notes = ["This call:"]
    notes.append(
        "- Direction: "
        + ("we called the customer." if call.direction == "out" else "the customer called us.")
    )
    if contact and contact.full_name:
        notes.append(f"- Customer name: {contact.full_name}")
    if camp is not None and (camp.reason or camp.name):
        notes.append(f"- Reason for the call: {camp.reason or camp.name}")
    memory = memory or {}
    remembered = [memory.get("summary") or ""] + [str(f) for f in memory.get("facts") or []]
    remembered = [r for r in remembered if r.strip()]
    if remembered:
        notes.append("- What we remember about this customer: " + " | ".join(remembered)[:1500])
    notes.append("- If they ask not to be called again: apologise, confirm it, say goodbye and end the call.")
    compiled = agent_prompt.compile_agent(
        db,
        org,
        agent,
        contact_name=contact.full_name if contact else "",
        call={
            "flags": flags,
            "statements": statements,
            "direction": call.direction,
            "notes": "\n".join(notes),
        },
    )
    km = KeyManager(db)
    compiled["llm_order"] = km.provider_order("llm")
    compiled["tts_order"] = km.provider_order("tts")
    compiled["realtime_order"] = km.provider_order("realtime")
    compiled["session_id"] = str(call.id)
    return apply_smart(compiled, smart, call)


@router.get("/calls/{call_id}/context")
def call_context(call_id: uuid.UUID) -> dict:
    """Last check right before dialing (DNC and Stop All are honored even if they changed a second ago)."""
    db, org, call = _call_session(call_id)
    with db:
        now = _now()
        if call.status in ENDED:
            return {"allowed": False, "reason": "ended"}
        if call.direction == "out":
            rules = Rules.load(db, org)
            gate = check_time(rules, now)
            reason = None if gate.allowed else gate.reason
            if reason is None and call.contact_id:
                contact = db.get(Contact, call.contact_id)
                camp = db.get(Campaign, call.campaign_id) if call.campaign_id else None
                d = check_contact(
                    db,
                    contact,
                    purpose=camp.purpose if camp else "service",
                    requested_callback=call.callback_id is not None,
                )
                reason = None if d.allowed else d.reason
            if reason:
                finish_call(
                    db,
                    call,
                    status="canceled" if reason in ("stopped", "prayer", "outside_hours") else "failed",
                    end_reason=reason,
                    hangup_by="system",
                    now=now,
                )
                db.commit()
                return {"allowed": False, "reason": reason}
        ctx = build_context(db, org, call)
        db.commit()
        return {"allowed": True, **ctx}


class CallEvent(BaseModel):
    status: Literal[
        "dialing",
        "ringing",
        "in_progress",
        "completed",
        "no_answer",
        "busy",
        "voicemail",
        "failed",
        "canceled",
    ]
    end_reason: str | None = Field(default=None, max_length=32)
    hangup_by: Literal["ai", "customer", "system"] | None = None
    duration: int | None = Field(default=None, ge=0, le=6 * 3600)
    transcript: list[dict] | None = None
    transferred_to: str | None = Field(default=None, max_length=200)


@router.post("/calls/{call_id}/events")
def call_event(call_id: uuid.UUID, body: CallEvent) -> dict:
    db, org, call = _call_session(call_id)
    with db:
        now = _now()
        if body.transcript is not None:
            call.transcript = [
                {"role": str(t.get("role", ""))[:16], "text": str(t.get("text", ""))[:4000]}
                for t in body.transcript[:500]
                if isinstance(t, dict)
            ]
        if body.transferred_to:
            call.transferred_to = body.transferred_to
        if body.status in ("dialing", "ringing", "in_progress"):
            advance(call, body.status, now)
        else:
            if body.status == "completed" and call.answered_at is None:
                call.answered_at = now  # answered without an explicit in_progress event
            finish_call(
                db,
                call,
                status=body.status,
                end_reason=body.end_reason or body.status,
                hangup_by=body.hangup_by,
                now=now,
                duration=body.duration,
            )
        db.commit()
        return {"ok": True, "status": call.status}


@router.put("/calls/{call_id}/recording")
async def upload_recording(call_id: uuid.UUID, request: Request) -> dict:
    limit = app_settings().max_recording_mb * 1024 * 1024
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "too_large")
    if not recordings.is_wav(bytes(data)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_wav")
    db, org, call = _call_session(call_id)
    with db:
        if not get_settings(db).recording_enabled:
            return {"ok": False, "reason": "recording_disabled"}
        rel, size = recordings.save(org.id, call.id, bytes(data), call.created_at or _now())
        call.recording_path, call.recording_bytes = rel, size
        db.commit()
        return {"ok": True, "bytes": size}


@router.get("/calls/{call_id}/sounds/{sound_id}")
def call_sound(call_id: uuid.UUID, sound_id: uuid.UUID):
    """1.9: the raw MP3/WAV of a sound linked to this call's agent (same company only). The
    voice-worker decodes it once to 8 kHz for the phone line and caches it."""
    from app.models import SoundAsset

    db, org, call = _call_session(call_id)
    with db:
        sound = db.get(SoundAsset, sound_id)
        if sound is None or not sound.storage_path or not os.path.isfile(sound.storage_path):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        return FileResponse(
            sound.storage_path,
            media_type=sound.content_type or "application/octet-stream",
            headers={"Cache-Control": "private, max-age=86400", "X-Sound-Kind": sound.kind},
        )


class TransferIn(BaseModel):
    member_id: uuid.UUID | None = None


@router.post("/calls/{call_id}/transfer")
def transfer(call_id: uuid.UUID, body: TransferIn) -> dict:
    """The agent wants a human. Returns who to dial; the SIM Box bridges the call after the AI leaves."""
    db, org, call = _call_session(call_id)
    with db:
        q = select(TeamMember).where(TeamMember.accepts_transfers.is_(True), TeamMember.phone != "")
        if body.member_id:
            q = q.where(TeamMember.id == body.member_id)
        member = db.execute(q.order_by(TeamMember.created_at)).scalars().first()
        if member is None:
            return {"ok": False, "reason": "no_one_available"}
        number = normalize_phone(member.phone) or member.phone
        call.transferred_to = f"{member.name} {number}"[:200]
        if call.contact_id:
            db.add(
                ContactEvent(
                    contact_id=call.contact_id,
                    kind="call_transfer",
                    title=member.name,
                    meta={"call_id": str(call.id), "by": "ai"},
                )
            )
        db.commit()
        return {"ok": True, "name": member.name, "number": number}


@router.post("/calls/{call_id}/opt-out")
def opt_out(call_id: uuid.UUID) -> dict:
    """Customer said "don't call me" during the call: added to Do-Not-Call immediately."""
    db, org, call = _call_session(call_id)
    with db:
        if not call.remote_number:
            return {"ok": False}
        apply_opt_out(db, call.remote_number, source="call", reason="customer asked during call", by="ai")
        db.commit()
        return {"ok": True}


class InboundIn(BaseModel):
    box: str = Field(default="main", max_length=64)
    device: str = Field(max_length=64)
    from_number: str = Field(default="", max_length=40)


def _inbound_contact(db, phone: str | None) -> Contact | None:
    """The caller's contact (created on their first call)."""
    contact = (
        db.execute(select(Contact).where(Contact.phone == phone)).scalar_one_or_none() if phone else None
    )
    if contact is None and phone:
        first = db.execute(select(PipelineStage).order_by(PipelineStage.position)).scalars().first()
        contact = Contact(phone=phone, source="inbound_call", stage_id=first.id if first else None)
        db.add(contact)
        db.flush()
        db.add(ContactEvent(contact_id=contact.id, kind="created", title="inbound_call", meta={"by": "ai"}))
    return contact


def _record_missed(db, line: SimLine, from_number: str, reason: str) -> Call:
    """An inbound call nobody answered (line takes no inbound calls, SIM Box could not reach the AI):
    keep it in Calls and let the missed-call callback (3.10) ring them back."""
    now = _now()
    phone = normalize_phone(from_number) if from_number else None
    contact = _inbound_contact(db, phone)
    call = Call(
        direction="in",
        status="ringing",
        contact_id=contact.id if contact else None,
        line_id=line.id,
        agent_id=line.inbound_agent_id,
        remote_number=phone or from_number,
        started_at=now,
    )
    db.add(call)
    db.flush()
    finish_call(db, call, status="no_answer", end_reason=reason[:32], hangup_by="system", now=now)
    return call


@router.post("/calls/inbound")
def inbound(body: InboundIn) -> dict:
    """A customer is calling one of our SIMs. Decide who answers and create the call + lead."""
    with SessionLocal() as raw:
        line = raw.execute(
            select(SimLine).where(SimLine.box == body.box, SimLine.device == body.device)
        ).scalar_one_or_none()
        org_id = line.org_id if line else None
    if org_id is None:
        return {"action": "reject", "reason": "unknown_line"}
    with scope_session(SessionLocal(), org_id) as db:
        org = db.get(Org, org_id)
        line = db.execute(
            select(SimLine).where(SimLine.box == body.box, SimLine.device == body.device)
        ).scalar_one()
        if not line.enabled:
            return {"action": "reject", "reason": "line_not_inbound"}
        if get_settings(db).calls_paused:
            return {"action": "reject", "reason": "stopped"}
        if line.direction == "outbound":
            # The SIM only makes calls; the caller is still a missed call worth calling back (3.10).
            _record_missed(db, line, body.from_number, "line_outbound_only")
            db.commit()
            return {"action": "reject", "reason": "line_not_inbound"}
        phone = normalize_phone(body.from_number) if body.from_number else None
        contact = _inbound_contact(db, phone)
        call = Call(
            direction="in",
            status="ringing",
            contact_id=contact.id if contact else None,
            line_id=line.id,
            agent_id=line.inbound_agent_id,
            remote_number=phone or body.from_number,
            started_at=_now(),
        )
        db.add(call)
        db.flush()
        call.flags = agent_flags(db, org, company="", reason="")
        ctx = build_context(db, org, call)
        db.commit()
        return {"action": "answer", "call_id": str(call.id), "context": ctx}


class MissedIn(BaseModel):
    box: str = Field(default="main", max_length=64)
    device: str = Field(max_length=64)
    from_number: str = Field(default="", max_length=40)
    reason: str = Field(default="voice_worker_unreachable", max_length=32)


@router.post("/calls/missed")
def missed(body: MissedIn) -> dict:
    """The SIM Box could not get an answer decision (voice-worker down): record the missed call so
    the AI rings the caller back once the service is up (dialplan fallback, 3.10)."""
    with SessionLocal() as raw:
        org_id = raw.execute(
            select(SimLine.org_id).where(SimLine.box == body.box, SimLine.device == body.device)
        ).scalar_one_or_none()
    if org_id is None:
        return {"ok": False, "reason": "unknown_line"}
    with scope_session(SessionLocal(), org_id) as db:
        line = db.execute(
            select(SimLine).where(SimLine.box == body.box, SimLine.device == body.device)
        ).scalar_one()
        if not line.enabled or get_settings(db).calls_paused:
            return {"ok": False, "reason": "not_taking_calls"}
        call = _record_missed(db, line, body.from_number, body.reason or "voice_worker_unreachable")
        db.commit()
        return {"ok": True, "call_id": str(call.id)}


@router.get("/calls/missed")
def missed_get(
    device: str = Query(max_length=64),
    box: str = Query(default="main", max_length=64),
    from_number: str = Query(default="", alias="from", max_length=40),
) -> PlainTextResponse:
    """Same as POST, for the Asterisk dialplan's CURL() (token as a header, plain-text answer)."""
    res = missed(MissedIn(box=box, device=device, from_number=from_number))
    return PlainTextResponse("ok" if res.get("ok") else f"no {res.get('reason', '')}")


class DeviceStatus(BaseModel):
    device: str = Field(max_length=64)
    status: Literal["online", "offline", "busy", "error", "unknown"] = "unknown"
    signal: int | None = Field(default=None, ge=0, le=100)
    volte: bool | None = None
    operator: str | None = Field(default=None, max_length=64)
    phone_number: str | None = Field(default=None, max_length=32)
    error: str | None = Field(default=None, max_length=500)


class Heartbeat(BaseModel):
    box: str = Field(default="main", max_length=64)
    devices: list[DeviceStatus] = Field(default_factory=list, max_length=64)


def apply_device_status(line: SimLine, dev: DeviceStatus, now: datetime) -> None:
    """One modem's report onto its line (shared with the paired-box report, routers/simbox.py)."""
    # "busy" is a modem state; our own call table decides line occupancy.
    line.status = "online" if dev.status == "busy" else dev.status
    line.signal, line.volte, line.last_seen_at = dev.signal, dev.volte, now
    line.last_error = dev.error
    if dev.operator:
        line.operator = dev.operator
    if dev.phone_number and not line.phone_number:
        line.phone_number = dev.phone_number


@router.post("/lines/heartbeat")
def lines_heartbeat(body: Heartbeat) -> dict:
    """The SIM Box reports each modem's state every ~30 s (services/simbox/health_reporter.py)."""
    now = _now()
    updated, unknown = 0, []
    for dev in body.devices:
        with SessionLocal() as raw:
            org_id = raw.execute(
                select(SimLine.org_id).where(SimLine.box == body.box, SimLine.device == dev.device)
            ).scalar_one_or_none()
        if org_id is None:
            unknown.append(dev.device)
            continue
        with scope_session(SessionLocal(), org_id) as db:
            line = db.execute(
                select(SimLine).where(SimLine.box == body.box, SimLine.device == dev.device)
            ).scalar_one()
            apply_device_status(line, dev, now)
            db.commit()
            updated += 1
    return {"updated": updated, "unknown": unknown}


def _call_intelligence_settings(db, org_id) -> dict:
    """The call's own company's Call Intelligence settings (defaults when it never changed them)."""
    from app.routers.call_intelligence import call_intelligence_settings_for

    try:
        return call_intelligence_settings_for(db, org_id)
    except Exception:  # noqa: BLE001
        return {}
