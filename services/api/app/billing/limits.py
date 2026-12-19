"""Plan limits, enforced on the server.

    check(db, org_id, "seats", adding=1)      -> raises LimitExceeded / SubscriptionInactive
    record_usage(db, org_id, "minutes", 3)   -> meter a finished call (rounded-up minutes)

Seats are counted from active users. Minutes are summed from `usage_records` for the current
month (platform timezone). Lines (phone lines / SIMs) are counted by a counter that the phones
module registers with `register_counter("lines", fn)`; until it exists, 0 lines are in use.
Orgs without a subscription row (created by the platform owner or the CLI, never by self-serve
sign-up) are "unmanaged": no limits until the platform owner assigns a plan in the owner console.
Every function takes an explicit org_id and filters by it, so it is safe from unscoped sessions too.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Metric, Plan, Subscription, SubStatus, UsageRecord, User

LIVE_STATUSES = {SubStatus.trialing.value, SubStatus.active.value}

Counter = Callable[[Session, uuid.UUID], int]
_counters: dict[str, Counter] = {}


class LimitExceeded(Exception):
    def __init__(self, metric: str, limit: int, used: int):
        super().__init__(f"{metric} limit {limit} reached ({used} used)")
        self.metric, self.limit, self.used = metric, limit, used


class SubscriptionInactive(Exception):
    def __init__(self, status: str):
        super().__init__(f"subscription is {status}")
        self.status = status


def register_counter(metric: str, fn: Counter) -> None:
    """Let another module say how many of a metric an org uses right now (e.g. connected SIMs)."""
    _counters[metric] = fn


def current_period(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return now.astimezone(ZoneInfo(get_settings().timezone)).strftime("%Y-%m")


def subscription_for(db: Session, org_id: uuid.UUID) -> Subscription | None:
    return db.execute(select(Subscription).where(Subscription.org_id == org_id)).scalar_one_or_none()


UNMANAGED = "none"  # org without a subscription: created by the platform owner/CLI, no limits


def effective_status(sub: Subscription | None, now: datetime | None = None) -> str:
    """Status after applying time: an ended trial is `expired`, an unpaid ended period is `past_due`."""
    if sub is None:
        return UNMANAGED
    now = now or datetime.now(UTC)
    if sub.status == SubStatus.trialing.value and sub.trial_ends_at and sub.trial_ends_at <= now:
        return SubStatus.expired.value
    if sub.status == SubStatus.active.value and sub.current_period_end and sub.current_period_end <= now:
        return SubStatus.canceled.value if sub.cancel_at_period_end else SubStatus.past_due.value
    return sub.status


def limits_for(db: Session, org_id: uuid.UUID) -> dict[str, int | None]:
    sub = subscription_for(db, org_id)
    if sub is None:  # unmanaged org (internal / created by the platform owner): unlimited
        return {m.value: None for m in Metric}
    plan = db.get(Plan, sub.plan_id)
    out: dict[str, int | None] = {m.value: getattr(plan, m.value) if plan else 0 for m in Metric}
    for key, value in (sub.limit_overrides or {}).items():
        if key in out:
            out[key] = value if value is None else int(value)
    return out


def usage_for(db: Session, org_id: uuid.UUID) -> dict[str, int]:
    seats = db.execute(
        select(func.count()).select_from(User).where(User.org_id == org_id, User.is_active.is_(True))
    ).scalar_one()
    minutes = db.execute(
        select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
            UsageRecord.org_id == org_id,
            UsageRecord.metric == Metric.minutes.value,
            UsageRecord.period == current_period(),
        )
    ).scalar_one()
    lines_fn = _counters.get(Metric.lines.value)
    lines = int(lines_fn(db, org_id)) if lines_fn else 0
    return {Metric.seats.value: int(seats), Metric.minutes.value: int(minutes), Metric.lines.value: lines}


def check(db: Session, org_id: uuid.UUID, metric: str, adding: int = 1) -> None:
    """Raise if adding `adding` units of `metric` would go over the plan, or the plan isn't live."""
    if metric not in {m.value for m in Metric}:
        raise ValueError(f"unknown metric {metric}")
    status = effective_status(subscription_for(db, org_id))
    if status != UNMANAGED and status not in LIVE_STATUSES:
        raise SubscriptionInactive(status)
    limit = limits_for(db, org_id)[metric]
    if limit is None:
        return
    used = usage_for(db, org_id)[metric]
    if used + adding > limit:
        raise LimitExceeded(metric, limit, used)


def record_usage(
    db: Session, org_id: uuid.UUID, metric: str, quantity: int, source: str = "", ref: str | None = None
) -> UsageRecord:
    row = UsageRecord(
        org_id=org_id, metric=metric, quantity=int(quantity), period=current_period(), source=source, ref=ref
    )
    db.add(row)
    db.flush()
    return row
