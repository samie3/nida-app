"""4.6: best time to call each lead, learned from past outcomes by hour and weekday.

How it learns (no model, just counting with smoothing so a few calls can't fool it):
  * every finished outbound call is one sample: answered or not, at (weekday, local hour),
  * the org-wide answer rate per hour and per weekday is the prior,
  * a lead's own history pulls its hours up or down (Bayesian smoothing, weight `PRIOR_WEIGHT`).

How the dialer uses it: when a lead comes up, if a clearly better slot exists within the next
`max_defer_hours` that is *also* allowed by every compliance rule (hours, days, prayer, the campaign
window), the lead is moved to that slot instead of being called now. Callbacks the customer asked for
are never moved. Until the org has `min_samples` finished calls, nothing is moved.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compliance.engine import Rules, check_time, parse_hhmm
from app.models import Call, Campaign, Org

FINISHED = ("completed", "no_answer", "busy", "voicemail", "failed")
LOOKBACK_DAYS = 180
PRIOR_WEIGHT = 3.0  # how many "virtual calls" the org-wide rate is worth for one lead
BETTER_BY = 1.25  # defer only if the best slot is at least 25 % better than now
NEUTRAL = 0.5


@dataclass
class Sample:
    weekday: int
    hour: int
    answered: bool


@dataclass
class Profile:
    """Answer-rate estimates for one lead (or the whole org when `contact_id` is None)."""

    hour_rate: dict[int, float] = field(default_factory=dict)
    weekday_factor: dict[int, float] = field(default_factory=dict)
    samples: int = 0
    org_samples: int = 0
    overall: float = NEUTRAL

    def score(self, weekday: int, hour: int) -> float:
        return self.hour_rate.get(hour, self.overall) * self.weekday_factor.get(weekday, 1.0)

    def best_hours(self, n: int = 3) -> list[int]:
        return [h for h, _ in sorted(self.hour_rate.items(), key=lambda kv: kv[1], reverse=True)[:n]]


def is_answered(call: Call) -> bool:
    return call.answered_at is not None and call.status == "completed" and call.outcome != "voicemail"


def samples(db: Session, org: Org, now: datetime, contact_id: uuid.UUID | None = None) -> list[Sample]:
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    q = select(Call).where(
        Call.direction == "out",
        Call.status.in_(FINISHED),
        Call.started_at.is_not(None),
        Call.started_at >= now - timedelta(days=LOOKBACK_DAYS),
    )
    if contact_id is not None:
        q = q.where(Call.contact_id == contact_id)
    out = []
    for call in db.execute(q.limit(20000)).scalars():
        local = call.started_at.astimezone(tz)
        out.append(Sample(local.weekday(), local.hour, is_answered(call)))
    return out


def build_profile(org_samples: list[Sample], lead_samples: list[Sample] | None = None) -> Profile:
    """Pure function (tested directly): org prior + the lead's own history."""
    p = Profile(org_samples=len(org_samples), samples=len(lead_samples or []))
    if not org_samples:
        return p
    total_ans = sum(s.answered for s in org_samples)
    overall = (total_ans + NEUTRAL * PRIOR_WEIGHT) / (len(org_samples) + PRIOR_WEIGHT)
    p.overall = overall
    by_hour: dict[int, list[int]] = {}
    by_day: dict[int, list[int]] = {}
    for s in org_samples:
        by_hour.setdefault(s.hour, [0, 0])
        by_hour[s.hour][0] += s.answered
        by_hour[s.hour][1] += 1
        by_day.setdefault(s.weekday, [0, 0])
        by_day[s.weekday][0] += s.answered
        by_day[s.weekday][1] += 1
    org_hour = {h: (a + overall * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT) for h, (a, n) in by_hour.items()}
    p.weekday_factor = {
        d: ((a + overall * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT)) / overall if overall else 1.0
        for d, (a, n) in by_day.items()
    }
    lead_hour: dict[int, list[int]] = {}
    for s in lead_samples or []:
        lead_hour.setdefault(s.hour, [0, 0])
        lead_hour[s.hour][0] += s.answered
        lead_hour[s.hour][1] += 1
    hours = set(org_hour) | set(lead_hour)
    for h in hours:
        prior = org_hour.get(h, overall)
        a, n = lead_hour.get(h, [0, 0])
        p.hour_rate[h] = (a + prior * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT)
    return p


def profile_for(db: Session, org: Org, contact_id: uuid.UUID | None, now: datetime) -> Profile:
    org_s = samples(db, org, now)
    lead_s = samples(db, org, now, contact_id) if contact_id else []
    return build_profile(org_s, lead_s)


@dataclass
class Plan:
    call_now: bool
    reason: str  # learning | good_now | better_later | no_better_slot
    best_at: datetime | None = None
    now_score: float = 0.0
    best_score: float = 0.0


def plan(
    profile: Profile,
    rules: Rules,
    now: datetime,
    *,
    window=None,
    days=None,
    end_at: datetime | None = None,
    min_samples: int = 20,
    max_defer_hours: int = 48,
) -> Plan:
    """Call now, or move to the best allowed hour within `max_defer_hours`. Pure: easy to test."""
    if profile.org_samples < min_samples:
        return Plan(True, "learning")
    local = now.astimezone(rules.tz)
    now_score = profile.score(local.weekday(), local.hour)
    best_at, best_score = None, now_score
    slot = local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    limit = local + timedelta(hours=max_defer_hours)
    while slot <= limit:
        if end_at and slot >= end_at:
            break
        probe = slot + timedelta(minutes=5)
        # Only move a lead to an hour we have real evidence for (never to an untried hour).
        if slot.hour in profile.hour_rate and check_time(rules, probe, window=window, days=days).allowed:
            s = profile.score(slot.weekday(), slot.hour)
            if s > best_score:
                best_at, best_score = probe, s
        slot += timedelta(hours=1)
    if best_at is None or best_score < now_score * BETTER_BY:
        return Plan(True, "good_now" if best_at is None else "no_better_slot", None, now_score, best_score)
    return Plan(False, "better_later", best_at, now_score, best_score)


def campaign_window(camp: Campaign):
    return (parse_hhmm(camp.window_start), parse_hhmm(camp.window_end))


def heatmap(db: Session, org: Org, now: datetime) -> dict:
    """7 x 24 grid of calls and answer rate, for the Best time screen."""
    grid = [[{"calls": 0, "answered": 0} for _ in range(24)] for _ in range(7)]
    rows = samples(db, org, now)
    for s in rows:
        cell = grid[s.weekday][s.hour]
        cell["calls"] += 1
        cell["answered"] += int(s.answered)
    prof = build_profile(rows)
    return {
        "samples": len(rows),
        "overall_rate": round(prof.overall, 4) if rows else None,
        "best_hours": prof.best_hours(3),
        "grid": [
            [{**c, "rate": round(c["answered"] / c["calls"], 4) if c["calls"] else None} for c in day]
            for day in grid
        ],
    }
