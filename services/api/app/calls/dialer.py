"""The dialer: every few seconds the jobs worker calls `run_tick()`.

For each active org it:
  1. frees lines held by stuck calls,
  2. asks the compliance engine whether calling is allowed right now (Stop All, hours, prayer),
  3. finds free lines (enabled, online, not busy, rested, under the SIM's daily cap),
  4. picks due callbacks first, then leads from running campaigns (round robin, respecting each
     campaign's schedule window, max concurrent calls and daily limit),
  5. re-checks each contact (DNC, consent) and hands the call to the voice-worker.

Everything runs on a tenant-scoped session per org, so one org's tick can never touch another's rows.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app import clock
from app.calls import missed, reputation
from app.calls.dispatch import Dispatcher, DispatchError, get_dispatcher
from app.calls.lifecycle import finish_call
from app.compliance.engine import Decision, Rules, check_contact, check_time, get_settings, parse_hhmm
from app.config import get_settings as app_settings
from app.db import SessionLocal
from app.models import (
    ACTIVE_CALL_STATUSES,
    BusinessProfile,
    Call,
    Callback,
    Campaign,
    CampaignLead,
    Contact,
    Org,
    SimLine,
)
from app.smart import dialer_hooks as smart_hooks
from app.tenancy import scope_session

log = logging.getLogger("nida.dialer")
TICK_LOCK = 774201  # pg advisory lock id: only one dialer tick runs at a time


def now_utc() -> datetime:
    return clock.now()


def local_day_start(org: Org, now: datetime) -> datetime:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    local = now.astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass
class TickResult:
    org_id: str
    gate: str = "ok"
    until: str | None = None
    placed: list[str] = field(default_factory=list)
    blocked: dict[str, int] = field(default_factory=dict)
    failed: int = 0
    free_lines: int = 0


def run_tick(now: datetime | None = None, dispatcher: Dispatcher | None = None) -> list[TickResult]:
    now = now or now_utc()
    dispatcher = dispatcher or get_dispatcher()
    results: list[TickResult] = []
    with SessionLocal() as lock_db:
        got = lock_db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": TICK_LOCK}).scalar_one()
        if not got:
            return results
        try:
            org_ids = lock_db.execute(select(Org.id).where(Org.is_active.is_(True))).scalars().all()
            for org_id in org_ids:
                with scope_session(SessionLocal(), org_id) as db:
                    org = db.get(Org, org_id)
                    try:
                        results.append(org_tick(db, org, now, dispatcher))
                    except Exception:  # one org's problem must not stop the others
                        db.rollback()
                        log.exception("dialer tick failed for org %s", org_id)
        finally:
            lock_db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TICK_LOCK})
    return results


def sweep_stale(db: Session, now: datetime) -> int:
    s = app_settings()
    stale_dial = now - timedelta(seconds=s.stale_dial_seconds)
    too_long = now - timedelta(minutes=s.max_call_minutes)
    rows = (
        db.execute(
            select(Call).where(
                or_(
                    Call.status.in_(("queued", "dialing", "ringing")) & (Call.created_at < stale_dial),
                    (Call.status == "in_progress") & (Call.answered_at < too_long),
                )
            )
        )
        .scalars()
        .all()
    )
    for call in rows:
        finish_call(db, call, status="failed", end_reason="timeout", hangup_by="system", now=now)
    return len(rows)


def free_lines(db: Session, org: Org, now: datetime) -> list[SimLine]:
    lines = (
        db.execute(
            select(SimLine)
            .where(
                SimLine.enabled.is_(True),
                SimLine.status == "online",
                SimLine.direction.in_(("both", "outbound")),
            )
            .order_by(SimLine.name)
        )
        .scalars()
        .all()
    )
    if not lines:
        return []
    ids = [ln.id for ln in lines]
    busy = set(
        db.execute(
            select(Call.line_id).where(Call.line_id.in_(ids), Call.status.in_(ACTIVE_CALL_STATUSES))
        ).scalars()
    )
    day_start = local_day_start(org, now)
    today = dict(
        db.execute(
            select(Call.line_id, func.count())
            .where(Call.line_id.in_(ids), Call.direction == "out", Call.created_at >= day_start)
            .group_by(Call.line_id)
        ).all()
    )
    # The rest gap protects the SIM from looking like an auto-dialer: only our own outbound calls count
    # (a customer calling in, or a missed inbound call, must not delay the call-back).
    last_end = dict(
        db.execute(
            select(Call.line_id, func.max(Call.ended_at))
            .where(Call.line_id.in_(ids), Call.direction == "out")
            .group_by(Call.line_id)
        ).all()
    )
    out = []
    for ln in lines:
        if ln.id in busy or today.get(ln.id, 0) >= ln.daily_cap:
            continue
        if ln.rested_until is not None and ln.rested_until > now:
            continue  # 3.9 SIM reputation: resting after a low answer rate
        ended = last_end.get(ln.id)
        if ended and ended + timedelta(seconds=ln.rest_seconds) > now:
            continue  # SIM rest period between calls
        out.append(ln)
    return out


def _campaign_open(rules: Rules, c: Campaign, now: datetime):
    if c.start_at and c.start_at > now:
        return None
    if c.end_at and c.end_at <= now:
        return None
    window = (parse_hhmm(c.window_start), parse_hhmm(c.window_end))
    return check_time(rules, now, window=window, days=c.days)


def org_tick(db: Session, org: Org, now: datetime, dispatcher: Dispatcher) -> TickResult:
    res = TickResult(org_id=str(org.id))
    sweep_stale(db, now)
    complete_finished_campaigns(db, now)
    db.commit()

    try:  # 3.9 SIM reputation (rest / wake lines); never blocks the dialer
        with db.begin_nested():
            reputation.evaluate(db, org, now)
        db.commit()
    except Exception:  # noqa: BLE001
        log.exception("sim reputation check failed for org %s", org.id)

    rules = Rules.load(db, org)
    gate = check_time(rules, now)
    if not gate.allowed:
        res.gate, res.until = gate.reason, gate.until.isoformat() if gate.until else None
        db.commit()
        return res

    lines = free_lines(db, org, now)
    res.free_lines = len(lines)
    if not lines:
        return res
    profile = db.execute(select(BusinessProfile)).scalar_one_or_none()
    company = (profile.name if profile else "") or org.name

    # Work queue: due callbacks first, then running campaigns in round robin.
    callbacks = list(
        db.execute(
            select(Callback)
            .where(Callback.status == "pending", Callback.due_at <= now)
            .order_by(Callback.due_at)
            .limit(len(lines) * 3)
        ).scalars()
    )
    campaigns = []
    for c in db.execute(
        select(Campaign).where(Campaign.status == "running").order_by(Campaign.created_at)
    ).scalars():
        d = _campaign_open(rules, c, now)
        if d is not None and d.allowed:
            campaigns.append(c)
    day_start = local_day_start(org, now)

    for line in lines:
        placed = False
        while callbacks and not placed:
            cb = callbacks.pop(0)
            placed = _place_callback(db, org, cb, line, now, dispatcher, company, res)
        if placed:
            continue
        for _ in range(len(campaigns)):
            if not campaigns:
                break
            camp = campaigns.pop(0)
            if camp.line_ids and str(line.id) not in {str(x) for x in camp.line_ids}:
                campaigns.append(camp)
                continue
            if not _campaign_has_room(db, camp, day_start):
                continue  # full for now; drop from this tick
            placed = _place_campaign_lead(db, org, camp, line, now, dispatcher, company, res)
            campaigns.append(camp)  # round robin
            if placed:
                break
    return res


def _campaign_has_room(db: Session, camp: Campaign, day_start: datetime) -> bool:
    active = db.execute(
        select(func.count()).where(Call.campaign_id == camp.id, Call.status.in_(ACTIVE_CALL_STATUSES))
    ).scalar_one()
    if active >= camp.max_concurrent:
        return False
    today = db.execute(
        select(func.count()).where(Call.campaign_id == camp.id, Call.created_at >= day_start)
    ).scalar_one()
    return today < camp.daily_limit


def _place_campaign_lead(db, org, camp, line, now, dispatcher, company, res) -> bool:
    # Up to 20 skips per line per tick (blocked leads are marked and skipped).
    for _ in range(20):
        lead = (
            db.execute(
                select(CampaignLead)
                .where(
                    CampaignLead.campaign_id == camp.id,
                    CampaignLead.status == "pending",
                    or_(CampaignLead.next_attempt_at.is_(None), CampaignLead.next_attempt_at <= now),
                )
                .order_by(CampaignLead.next_attempt_at.asc().nulls_first(), CampaignLead.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            .scalars()
            .first()
        )
        if lead is None:
            return False
        contact = db.get(Contact, lead.contact_id)
        decision = check_contact(db, contact, purpose=camp.purpose) if contact else None
        if decision is None or not decision.allowed:
            reason = decision.reason if decision else "missing_contact"
            lead.status, lead.block_reason = "blocked", reason
            res.blocked[reason] = res.blocked.get(reason, 0) + 1
            db.commit()
            continue
        # Phase 4.6: a clearly better (and allowed) hour soon for this lead? Move it there.
        later = smart_hooks.defer_until(db, org, camp, contact, lead, now)
        if later is not None:
            lead.next_attempt_at = later
            res.blocked["best_time"] = res.blocked.get("best_time", 0) + 1
            db.commit()
            continue
        call = Call(
            direction="out",
            status="queued",
            contact_id=contact.id,
            campaign_id=camp.id,
            campaign_lead_id=lead.id,
            line_id=line.id,
            agent_id=camp.agent_id,
            remote_number=contact.phone,
        )
        db.add(call)
        lead.status = "calling"
        lead.attempts += 1
        db.flush()
        lead.last_call_id = call.id
        smart_hooks.on_call_created(db, camp, contact, call)  # Phase 4.7: A/B variant
        return _dispatch(db, org, call, line, now, dispatcher, company, camp.reason, res)
    return False


def _place_callback(db, org, cb: Callback, line, now, dispatcher, company, res) -> bool:
    contact = db.get(Contact, cb.contact_id)
    camp = db.get(Campaign, cb.campaign_id) if cb.campaign_id else None
    decision = (
        check_contact(db, contact, purpose=camp.purpose if camp else "service", requested_callback=True)
        if contact
        else None
    )
    if decision is not None and decision.allowed and cb.source == missed.SOURCE:
        if missed.consent_revoked(db, contact.id):  # 3.10: they withdrew consent since calling us
            decision = Decision(False, "consent_revoked")
    if decision is None or not decision.allowed:
        cb.status, cb.note = "canceled", decision.reason if decision else "missing_contact"
        db.commit()
        return False
    call = Call(
        direction="out",
        status="queued",
        contact_id=contact.id,
        campaign_id=cb.campaign_id,
        callback_id=cb.id,
        line_id=line.id,
        agent_id=camp.agent_id if camp else None,
        remote_number=contact.phone,
    )
    db.add(call)
    cb.status = "calling"
    db.flush()
    reason = cb.requested_text and f"callback: {cb.requested_text}" or (camp.reason if camp else "")
    if cb.source == missed.SOURCE:
        reason = missed.reason_text(org.locale)
    return _dispatch(db, org, call, line, now, dispatcher, company, reason, res)


def _dispatch(db, org, call: Call, line: SimLine, now, dispatcher, company, reason, res) -> bool:
    from app.compliance.engine import agent_flags

    call.flags = agent_flags(db, org, company=company, reason=reason or "")
    call.started_at = now
    db.commit()
    payload = {
        "call_id": str(call.id),
        "org_id": str(org.id),
        "to": call.remote_number,
        "line": {"id": str(line.id), "box": line.box, "device": line.device},
        "agent_id": str(call.agent_id) if call.agent_id else None,
    }
    try:
        dispatcher.originate(payload)
    except DispatchError as exc:
        log.warning("originate failed for %s: %s", call.id, exc)
        finish_call(db, call, status="failed", end_reason="dispatch_failed", hangup_by="system", now=now)
        db.commit()
        res.failed += 1
        return False
    res.placed.append(str(call.id))
    return True


def complete_finished_campaigns(db: Session, now: datetime) -> None:
    for camp in db.execute(select(Campaign).where(Campaign.status == "running")).scalars():
        open_leads = db.execute(
            select(func.count()).where(
                CampaignLead.campaign_id == camp.id,
                CampaignLead.status.in_(("pending", "calling", "callback")),
            )
        ).scalar_one()
        if open_leads == 0 or (camp.end_at and camp.end_at <= now):
            camp.status = "completed"


def org_status(db: Session, org: Org, now: datetime) -> dict:
    """What the dashboard shows at the top of Calls/Campaigns: can we call right now, and why not."""
    rules = Rules.load(db, org)
    d = check_time(rules, now)
    s = get_settings(db)
    return {
        "paused": s.calls_paused,
        "paused_at": s.paused_at,
        "paused_by": s.paused_by,
        "can_call_now": d.allowed,
        "reason": d.reason,
        "until": d.until,
        "detail": d.detail,
    }


def new_id() -> uuid.UUID:
    return uuid.uuid4()
