"""3.9 SIM reputation: rest a SIM line before the carrier flags it.

Carriers (and the "spam" labels on people's phones) watch for numbers whose calls are rarely
answered. On every dialer tick, for each outbound-capable line:

* answer rate = answered calls / finished outbound calls, over the line's most recent
  `reputation_window_calls` calls (default 30) that ended after `reputation_since` (so a rested
  SIM starts with a clean sheet),
* only with at least `reputation_min_sample` such calls (default 15) is the rate trusted,
* below `reputation_min_answer_rate` % (default 25) the line rests for `reputation_rest_hours`
  (default 12): the dialer skips it, the Phones screen shows it, the owner is notified once.

Calls that never reached the network because of us (dispatch/line errors, DNC, Stop All) don't
count: only answered / no answer / busy / voicemail do. An admin can end a rest early ("Wake now").
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Call, Org, PhoneSettings, SimLine

log = logging.getLogger("nida.reputation")

COUNTED = ("completed", "no_answer", "busy", "voicemail")


def answered(call: Call) -> bool:
    return call.status == "completed" and call.answered_at is not None


def recent_rate(db: Session, line: SimLine, settings: PhoneSettings) -> tuple[int | None, int]:
    """(answer rate %, sample size) over the line's recent outbound calls. Rate None = too few calls."""
    q = select(Call).where(
        Call.line_id == line.id,
        Call.direction == "out",
        Call.status.in_(COUNTED),
        Call.ended_at.is_not(None),
    )
    if line.reputation_since is not None:
        q = q.where(Call.ended_at >= line.reputation_since)
    window = max(1, settings.reputation_window_calls or 30)
    calls = list(db.execute(q.order_by(Call.ended_at.desc()).limit(window)).scalars())
    n = len(calls)
    if n == 0 or n < max(1, settings.reputation_min_sample or 1):
        return None, n
    return round(100 * sum(1 for c in calls if answered(c)) / n), n


def is_resting(line: SimLine, now: datetime) -> bool:
    return line.rested_until is not None and line.rested_until > now


def wake(line: SimLine, now: datetime) -> None:
    """End a rest (time is up, or an admin pressed "Wake now"): the SIM starts a fresh sample."""
    line.rested_until = None
    line.rest_reason = None
    line.reputation_since = now


def evaluate(db: Session, org: Org, now: datetime) -> list[SimLine]:
    """Wake lines whose rest is over and rest lines whose answer rate fell too low. Returns the
    lines rested by this call (already notified)."""
    from app.calls.alerts import alert_owner, get_phone_settings, text_for
    from app.calls.watchdog import open_incident, resolve_incident

    settings = get_phone_settings(db)
    lines = list(
        db.execute(
            select(SimLine).where(SimLine.enabled.is_(True), SimLine.direction.in_(("both", "outbound")))
        ).scalars()
    )
    rested: list[SimLine] = []
    for line in lines:
        if line.rested_until is not None and line.rested_until <= now:
            wake(line, now)
            resolve_incident(db, org, "sim_rested", str(line.id), now, notify=False)
        if is_resting(line, now) or not settings.reputation_enabled:
            continue
        rate, n = recent_rate(db, line, settings)
        if rate is None or rate >= settings.reputation_min_answer_rate:
            continue
        hours = max(1, settings.reputation_rest_hours or 12)
        line.rested_until = now + timedelta(hours=hours)
        line.rest_reason = "low_answer_rate"
        line.rest_answer_rate = rate
        rested.append(line)
        log.warning("line %s rested for %sh: answer rate %s%% over %s calls", line.id, hours, rate, n)
        title, body = text_for(
            org,
            "sim_rested",
            name=line.name,
            n=n,
            rate=rate,
            min=settings.reputation_min_answer_rate,
            hours=hours,
        )
        incident, new = open_incident(db, "sim_rested", str(line.id), now, title=title, detail=body)
        if new:
            alert_owner(db, org, now, title, body)
            incident.alerted_at = now
    db.flush()
    return rested
