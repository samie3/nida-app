"""4.8: reactivation. Old clients not contacted for `every_days` (default 90) join a rolling campaign.

Each rule owns one campaign ("Reactivation: <name>"). The daily run adds eligible contacts to it (or
re-opens their finished lead), and starts the campaign. The dialer then calls them like any other lead,
so hours, prayer pause, caps, DNC and consent all still apply. Contacts that fail the consent / DNC
check are not even added (counted in `last_stats`).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.compliance.engine import check_contact
from app.models import Campaign, CampaignLead, Contact, ContactTag, ReactivationRule

RUN_EVERY = timedelta(hours=20)  # once a day, with slack for a late cron


def _ids(values) -> list[uuid.UUID]:
    out = []
    for v in values or []:
        try:
            out.append(uuid.UUID(str(v)))
        except ValueError:
            continue
    return out


def candidates(db: Session, rule: ReactivationRule, now: datetime) -> list[Contact]:
    cutoff = now - timedelta(days=max(1, rule.every_days))
    q = select(Contact).where(
        Contact.phone.is_not(None),
        or_(
            Contact.last_contacted_at <= cutoff,
            and_(Contact.last_contacted_at.is_(None), Contact.created_at <= cutoff),
        ),
    )
    stages = _ids(rule.stage_ids)
    if stages:
        q = q.where(Contact.stage_id.in_(stages))
    tags = _ids(rule.tag_ids)
    if tags:
        q = q.where(Contact.id.in_(select(ContactTag.contact_id).where(ContactTag.tag_id.in_(tags))))
    return list(db.execute(q.order_by(Contact.last_contacted_at.asc().nulls_first()).limit(5000)).scalars())


def ensure_campaign(db: Session, rule: ReactivationRule) -> Campaign:
    camp = db.get(Campaign, rule.campaign_id) if rule.campaign_id else None
    if camp is None:
        camp = Campaign(
            name=f"Reactivation: {rule.name}"[:200],
            status="draft",
            purpose=rule.purpose,
            agent_id=rule.agent_id,
            reason=rule.reason,
        )
        db.add(camp)
        db.flush()
        rule.campaign_id = camp.id
    camp.agent_id, camp.purpose, camp.reason = rule.agent_id, rule.purpose, rule.reason
    return camp


def run_rule(db: Session, rule: ReactivationRule, now: datetime, force: bool = False) -> dict:
    if not rule.enabled and not force:
        return {"skipped": "disabled"}
    if not force and rule.last_run_at and now - rule.last_run_at < RUN_EVERY:
        return {"skipped": "not_due"}
    camp = ensure_campaign(db, rule)
    existing = {
        lead.contact_id: lead
        for lead in db.execute(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).scalars()
    }
    added = reopened = blocked = already = 0
    for contact in candidates(db, rule, now):
        if added + reopened >= rule.max_per_run:
            break
        lead = existing.get(contact.id)
        if lead is not None and lead.status in ("pending", "calling", "callback"):
            already += 1
            continue
        decision = check_contact(db, contact, purpose=rule.purpose)
        if not decision.allowed:
            blocked += 1
            continue
        if lead is None:
            db.add(CampaignLead(campaign_id=camp.id, contact_id=contact.id))
            added += 1
        else:
            lead.status, lead.attempts, lead.next_attempt_at, lead.block_reason = "pending", 0, None, None
            reopened += 1
    if (added or reopened) and camp.status in ("draft", "completed"):
        camp.status, camp.started_at = "running", camp.started_at or now
    rule.last_run_at = now
    rule.last_stats = {
        "added": added,
        "reopened": reopened,
        "blocked": blocked,
        "already_queued": already,
        "at": now.isoformat(),
    }
    return rule.last_stats


def run_all(db: Session, now: datetime) -> dict:
    totals = {"rules": 0, "added": 0, "reopened": 0, "blocked": 0}
    for rule in db.execute(select(ReactivationRule).where(ReactivationRule.enabled.is_(True))).scalars():
        r = run_rule(db, rule, now)
        if "skipped" in r:
            continue
        totals["rules"] += 1
        for k in ("added", "reopened", "blocked"):
            totals[k] += r[k]
    return totals
