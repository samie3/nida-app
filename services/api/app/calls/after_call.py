"""After-call AI: transcript -> summary, outcome, sentiment, next step, callback, opt-out, memory.

Runs in the background (the jobs worker calls /internal/after-call/run). Works in layers so a
missing AI key never loses a promise made on the phone:
  1. transcript from the voice-worker, or speech-to-text of the recording (key_manager "stt"),
  2. one JSON analysis from the org's LLM chain (key_manager "llm"),
  3. rule-based checks that always run: opt-out phrases and callback times (Arabic + English).
"""

import json
import logging
import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.ai.providers import complete_json, transcribe
from app.calls import recordings
from app.compliance.callbacks import detect_opt_out, normalize, parse_callback
from app.compliance.engine import Rules, apply_opt_out, next_allowed
from app.compliance.prayer import prayer_times
from app.db import SessionLocal
from app.key_manager import AllProvidersFailed, ProviderError
from app.models import (
    BusinessProfile,
    Call,
    Callback,
    CampaignLead,
    Contact,
    ContactEvent,
    ContactMemory,
    Org,
)
from app.tenancy import scope_session

log = logging.getLogger("nida.after_call")

OUTCOMES = (
    "interested",
    "not_interested",
    "callback",
    "meeting",
    "opt_out",
    "wrong_number",
    "voicemail",
    "other",
)
SENTIMENTS = ("positive", "neutral", "negative")
MEMORY_KEEP = 5  # past call summaries kept in contact memory
FACTS_KEEP = 30
CALLBACK_VERB = re.compile(
    r"كلمني|كلموني|اتصل|اتصلوا|اتصلي|تواصل|رن علي|ارجع اتصل|call me|call back|ring me|reach me|try me"
)

SYSTEM = """You review a finished phone call between an AI agent of a Saudi business and a customer.
Reply with ONE JSON object only, keys:
  "summary": 2-3 short sentences in the language the customer spoke (Arabic if Arabic),
  "outcome": one of interested | not_interested | callback | meeting | opt_out | wrong_number
             | voicemail | other,
  "sentiment": positive | neutral | negative,
  "next_step": one short sentence (what the team should do next),
  "callback_requested": true only if the customer asked to be called back later,
  "callback_when": the customer's own words for when (e.g. "بكرة بعد العصر"), or "",
  "callback_at": ISO-8601 local date-time with offset for that moment, or null,
  "opt_out": true if the customer asked not to be called again,
  "facts": short facts worth remembering for the next call (preferences, objections, promises),
  "score": 0-100 how likely this customer is to buy.
Never invent facts that are not in the transcript."""


def _now() -> datetime:
    return clock.now()


def process_pending(now: datetime | None = None, limit: int = 20) -> dict:
    now = now or _now()
    done = failed = 0
    with SessionLocal() as raw:
        rows = raw.execute(
            select(Call.id, Call.org_id)
            .where(Call.ai_status == "pending")
            .order_by(Call.ended_at)
            .limit(limit)
        ).all()
    for call_id, org_id in rows:
        with scope_session(SessionLocal(), org_id) as db:
            call = db.get(Call, call_id)
            org = db.get(Org, org_id)
            if call is None or call.ai_status != "pending":
                continue
            try:
                process_call(db, org, call, now)
                db.commit()
                done += 1
            except Exception as exc:  # keep the queue moving; the error is shown on the call
                db.rollback()
                call = db.get(Call, call_id)
                call.ai_status, call.ai_error = "failed", f"{type(exc).__name__}: {exc}"[:500]
                db.commit()
                failed += 1
                log.exception("after-call failed for %s", call_id)
    purged = purge_old_recordings(now)
    from app.privacy import purge_sensitive_transcripts

    cleared = purge_sensitive_transcripts(now)  # 5.12 stricter retention for sensitive companies
    return {"processed": done, "failed": failed, "purged": purged, "transcripts_cleared": cleared}


AGENT_ROLES = ("agent", "assistant", "ai", "bot", "system")


def _customer_text(transcript: list[dict]) -> list[str]:
    turns = [t.get("text", "") for t in transcript if t.get("role") in ("customer", "user", "caller")]
    if not turns:  # unknown roles: use everything but our own side (the AI's words are not the customer's)
        turns = [t.get("text", "") for t in transcript if t.get("role") not in AGENT_ROLES]
    return [t for t in turns if t]


def _ensure_transcript(db: Session, org: Org, call: Call) -> list[dict]:
    if call.transcript:
        return list(call.transcript)
    if not call.recording_path:
        return []
    path = recordings.path_for(org.id, call.recording_path)
    if path is None:
        return []
    data = path.read_bytes()
    parts = recordings.split_stereo(data)
    try:
        if parts:
            customer, agent = (transcribe(db, p, org.locale or "ar") for p in parts)
            turns = [{"role": "customer", "text": customer}, {"role": "agent", "text": agent}]
        else:
            turns = [{"role": "mixed", "text": transcribe(db, data, org.locale or "ar")}]
    except (AllProvidersFailed, ProviderError) as exc:
        call.ai_error = f"stt: {exc}"[:500]
        return []
    turns = [t for t in turns if t["text"].strip()]
    call.transcript = turns
    return turns


def _sensitive(db: Session, org: Org) -> bool:
    from app.privacy import is_sensitive

    return is_sensitive(db, org.id)


def _memory_text(mem: ContactMemory | None) -> str:
    if not mem:
        return ""
    return mem.summary


def _analyse(db: Session, org: Org, call: Call, contact: Contact | None, transcript, local_now) -> dict:
    profile = db.execute(select(BusinessProfile)).scalar_one_or_none()
    mem = (
        db.execute(select(ContactMemory).where(ContactMemory.contact_id == contact.id)).scalar_one_or_none()
        if contact
        else None
    )
    lines = "\n".join(f"{t.get('role', '?')}: {t.get('text', '')}" for t in transcript)
    user = (
        f"Business: {(profile.name if profile else '') or org.name}\n"
        f"Now (customer's local time): {local_now.isoformat()} ({local_now.strftime('%A')})\n"
        f"Customer: {contact.full_name if contact else 'unknown'}\n"
        f"What we remember about them: {_memory_text(mem) or 'nothing yet'}\n"
        f"Transcript:\n{lines[:12000]}"
    )
    try:
        from app.privacy import SENSITIVE_RULE, is_sensitive

        return complete_json(db, SYSTEM + (SENSITIVE_RULE if is_sensitive(db, org.id) else ""), user)
    except (AllProvidersFailed, ProviderError, ValueError, json.JSONDecodeError, KeyError) as exc:
        call.ai_error = f"llm: {type(exc).__name__}: {exc}"[:500]
        return {}


def _parse_iso(value, tz: ZoneInfo) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def find_callback(
    analysis: dict, customer_turns: list[str], local_now: datetime, rules: Rules
) -> tuple[datetime, str] | None:
    """Decide the callback time. The AI says *whether*; our parser decides *when* (deterministic)."""
    have_ai = bool(analysis)
    if have_ai and not analysis.get("callback_requested") and analysis.get("outcome") != "callback":
        return None

    def prayers(d):
        return prayer_times(d, rules.latitude, rules.longitude, rules.tz, ramadan=rules.ramadan)

    candidates = [str(analysis.get("callback_when") or "")] if have_ai else []
    for turn in reversed(customer_turns):
        if have_ai or CALLBACK_VERB.search(normalize(turn)):
            candidates.append(turn)
    for text in candidates:
        parsed = parse_callback(text, local_now, prayers) if text.strip() else None
        if parsed:
            return parsed.at, parsed.matched
    at = _parse_iso(analysis.get("callback_at"), rules.tz) if have_ai else None
    if at and local_now < at < local_now + timedelta(days=60):
        return at, str(analysis.get("callback_when") or "")
    if have_ai:  # asked for a callback with no time: try again in 2 hours
        return local_now + timedelta(hours=2), str(analysis.get("callback_when") or "")
    return None


def process_call(db: Session, org: Org, call: Call, now: datetime) -> None:
    rules = Rules.load(db, org)
    local_now = now.astimezone(rules.tz)
    contact = db.get(Contact, call.contact_id) if call.contact_id else None
    transcript = _ensure_transcript(db, org, call)
    if not transcript:
        call.ai_status = "failed"
        call.ai_error = call.ai_error or "no_transcript"
        return
    customer = _customer_text(transcript)
    analysis = _analyse(db, org, call, contact, transcript, local_now)

    opt_out = bool(analysis.get("opt_out")) or any(detect_opt_out(t) for t in customer)
    callback = None if opt_out else find_callback(analysis, customer, local_now, rules)

    outcome = analysis.get("outcome") if analysis.get("outcome") in OUTCOMES else None
    if opt_out:
        outcome = "opt_out"
    elif callback and outcome in (None, "other", "interested"):
        outcome = "callback"
    call.outcome = outcome or "other"
    call.sentiment = analysis.get("sentiment") if analysis.get("sentiment") in SENTIMENTS else None
    call.summary = str(analysis.get("summary") or "")[:4000]
    call.next_step = str(analysis.get("next_step") or "")[:1000]

    if opt_out and contact and contact.phone:
        apply_opt_out(db, contact.phone, source="call", reason="customer asked during call", by="ai")
    if callback and contact:
        schedule_callback(db, rules, call, contact, callback[0], callback[1], now)
    if contact:
        _update_memory(db, contact, call, analysis, local_now)
        score = analysis.get("score")
        if isinstance(score, int | float) and 0 <= score <= 100:
            contact.score = int(score)
        db.add(
            ContactEvent(
                contact_id=contact.id,
                kind="call_summary",
                title=call.outcome,
                body="" if _sensitive(db, org) else call.summary,  # 5.12: no call text in the timeline
                meta={"call_id": str(call.id), "by": "ai", "next_step": call.next_step},
            )
        )
    call.ai_status = "done"
    if contact:
        from app.automations.engine import emit  # Phase 3 automations ("interested -> WhatsApp")

        emit(
            db,
            org,
            "call_outcome",
            contact.id,
            {"call_id": str(call.id), "outcome": call.outcome, "sentiment": call.sentiment or ""},
            dedupe=f"call:{call.id}",
            now=now,
        )


def schedule_callback(
    db: Session, rules: Rules, call: Call, contact: Contact, at: datetime, words: str, now: datetime
) -> Callback | None:
    when = next_allowed(rules, max(at, now)) or at
    cb = Callback(
        contact_id=contact.id,
        call_id=call.id,
        campaign_id=call.campaign_id,
        due_at=when,
        requested_text=words[:500],
        source="ai",
        note="" if when == at else "moved_out_of_quiet_or_prayer_time",
    )
    db.add(cb)
    if call.campaign_lead_id:
        lead = db.get(CampaignLead, call.campaign_lead_id)
        if lead and lead.status in ("done", "pending", "calling"):
            lead.status = "callback"
    return cb


def _update_memory(db: Session, contact: Contact, call: Call, analysis: dict, local_now: datetime) -> None:
    mem = db.execute(select(ContactMemory).where(ContactMemory.contact_id == contact.id)).scalar_one_or_none()
    if mem is None:
        mem = ContactMemory(contact_id=contact.id, summary="", facts=[])
        db.add(mem)
    facts = list(mem.facts or [])
    calls = [f for f in facts if isinstance(f, dict) and f.get("type") == "call"]
    plain = [f for f in facts if isinstance(f, str)]
    if call.summary:
        calls.insert(
            0,
            {
                "type": "call",
                "call_id": str(call.id),
                "date": local_now.date().isoformat(),
                "outcome": call.outcome,
                "summary": call.summary,
            },
        )
    for fact in analysis.get("facts") or []:
        if isinstance(fact, str) and fact.strip() and fact.strip() not in plain:
            plain.insert(0, fact.strip()[:300])
    calls, plain = calls[:MEMORY_KEEP], plain[:FACTS_KEEP]
    # Phase 4: keep the pre-call research note (smart/research.py) across calls.
    research = [f for f in facts if isinstance(f, dict) and f.get("type") == "research"]
    mem.facts = plain + calls + research
    lines = [f"- {c['date']} ({c['outcome']}): {c['summary']}" for c in calls]
    mem.summary = "\n".join(([" · ".join(plain[:8])] if plain else []) + lines)[:4000]


def memory_for_call(db: Session, contact_id: uuid.UUID | None) -> dict:
    """What the agent gets before the next call: facts + last call summaries."""
    if not contact_id:
        return {"summary": "", "facts": [], "past_calls": []}
    mem = db.execute(select(ContactMemory).where(ContactMemory.contact_id == contact_id)).scalar_one_or_none()
    if not mem:
        return {"summary": "", "facts": [], "past_calls": []}
    facts = [f for f in (mem.facts or []) if isinstance(f, str)]
    past = [f for f in (mem.facts or []) if isinstance(f, dict) and f.get("type") == "call"]
    return {"summary": mem.summary, "facts": facts, "past_calls": past}


def purge_old_recordings(now: datetime) -> int:
    """Delete recordings older than each org's retention setting (PDPL data minimisation)."""
    from app.models import ComplianceSettings

    count = 0
    with SessionLocal() as raw:
        settings = raw.execute(select(ComplianceSettings.org_id, ComplianceSettings)).all()
    from app.privacy import effective_retention

    for org_id, row in settings:
        days = effective_retention(row)[0]  # sensitive mode keeps recordings for less time
        if not days or days <= 0:
            continue
        cutoff = now - timedelta(days=days)
        with scope_session(SessionLocal(), org_id) as db:
            for call in db.execute(
                select(Call).where(Call.recording_path.is_not(None), Call.ended_at < cutoff).limit(500)
            ).scalars():
                recordings.delete(org_id, call.recording_path)
                call.recording_path, call.recording_bytes = None, 0
                count += 1
            db.commit()
    return count
