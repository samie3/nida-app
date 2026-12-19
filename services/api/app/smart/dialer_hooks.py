"""The two places the Phase 2 dialer asks Phase 4 for advice (kept here so dialer.py stays small).

* `defer_until()`: best time to call. Returns a later moment for this lead, or None = call now.
* `on_call_created()`: A/B test assignment (sets the call's agent to the lead's variant).
Both swallow their own errors: a smart upgrade must never stop the dialer.
"""

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.compliance.engine import Rules
from app.models import Call, Campaign, CampaignLead, Contact, Org
from app.smart import ab_test, best_time, get_smart

log = logging.getLogger("nida.smart")
_org_cache: dict[tuple, list] = {}


def _org_samples(db: Session, org: Org, now: datetime) -> list:
    key = (org.id, now.replace(second=0, microsecond=0))
    if key not in _org_cache:
        if len(_org_cache) > 32:
            _org_cache.clear()
        _org_cache[key] = best_time.samples(db, org, now)
    return _org_cache[key]


def defer_until(db: Session, org: Org, camp: Campaign, contact: Contact, lead: CampaignLead, now: datetime):
    try:
        s = get_smart(db)
        if not s.best_time_enabled:
            return None
        org_s = _org_samples(db, org, now)
        if len(org_s) < s.best_time_min_samples:
            return None
        prof = best_time.build_profile(org_s, best_time.samples(db, org, now, contact.id))
        p = best_time.plan(
            prof,
            Rules.load(db, org),
            now,
            window=best_time.campaign_window(camp),
            days=camp.days,
            end_at=camp.end_at,
            min_samples=s.best_time_min_samples,
            max_defer_hours=s.best_time_max_defer_hours,
        )
        return None if p.call_now else p.best_at
    except Exception:  # noqa: BLE001
        log.exception("best-time check failed; calling now")
        return None


def on_call_created(db: Session, camp: Campaign, contact: Contact, call: Call) -> None:
    try:
        with db.begin_nested():
            ab_test.assign(db, camp, contact.id, call)
    except Exception:  # noqa: BLE001
        log.exception("A/B assignment failed; using the campaign agent")
