"""4.7: A/B test two scripts (two agents, or two saved versions of one agent) inside one campaign.

* Assignment is sticky per lead and balanced (the variant with fewer leads gets the next one).
* A "conversion" is a reached lead whose call ended with one of `goal_outcomes` (default meeting/interested).
* Significance: two-proportion z-test. With `auto_winner` on, once both variants have at least
  `min_per_variant` reached leads and p < 1 - confidence, the better variant wins: every new call uses it,
  and (with `apply_winner`) it becomes the campaign's agent.
"""

import math
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AbAssignment, AbTest, Agent, AgentVersion, Call, Campaign


def running_test(db: Session, campaign_id: uuid.UUID) -> AbTest | None:
    return (
        db.execute(
            select(AbTest)
            .where(AbTest.campaign_id == campaign_id, AbTest.status.in_(("running", "decided")))
            .order_by(AbTest.created_at.desc())
        )
        .scalars()
        .first()
    )


def variant(test: AbTest, key: str) -> dict | None:
    return next((v for v in test.variants or [] if v.get("key") == key), None)


def assign(db: Session, camp: Campaign, contact_id: uuid.UUID, call: Call) -> dict | None:
    """Pick the variant for this lead and point the call at its agent. Returns the variant or None."""
    test = running_test(db, camp.id)
    if test is None or not test.variants:
        return None
    row = db.execute(
        select(AbAssignment).where(AbAssignment.test_id == test.id, AbAssignment.contact_id == contact_id)
    ).scalar_one_or_none()
    if test.status == "decided" and test.winner:
        key = test.winner
    elif row is not None:
        key = row.variant
    else:
        counts = dict(
            db.execute(
                select(AbAssignment.variant, func.count())
                .where(AbAssignment.test_id == test.id)
                .group_by(AbAssignment.variant)
            ).all()
        )
        key = min((v["key"] for v in test.variants), key=lambda k: (counts.get(k, 0), k))
    if row is None:
        row = AbAssignment(test_id=test.id, contact_id=contact_id, variant=key)
        db.add(row)
    elif test.status != "decided":
        row.variant = key
    row.last_call_id = call.id
    v = variant(test, key) or {}
    if v.get("agent_id"):
        call.agent_id = uuid.UUID(str(v["agent_id"]))
    return {"test_id": str(test.id), "variant": key, "version": v.get("version")}


def assignment_for_call(db: Session, call: Call) -> dict | None:
    row = db.execute(select(AbAssignment).where(AbAssignment.last_call_id == call.id)).scalar_one_or_none()
    if row is None:
        return None
    test = db.get(AbTest, row.test_id)
    v = variant(test, row.variant) if test else None
    return {"test_id": str(row.test_id), "variant": row.variant, "version": (v or {}).get("version")}


def agent_for_variant(db: Session, v: dict) -> Agent | None:
    """The agent to run; a pinned older version is rebuilt (unsaved) from its snapshot."""
    agent = db.get(Agent, uuid.UUID(str(v["agent_id"]))) if v.get("agent_id") else None
    pinned = v.get("version")
    if agent is None or not pinned or pinned == agent.version:
        return agent
    snap = db.execute(
        select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == pinned)
    ).scalar_one_or_none()
    if snap is None:
        return agent
    ghost = Agent(id=agent.id, org_id=agent.org_id, version=pinned, is_active=True)
    for k, val in (snap.snapshot or {}).items():
        if hasattr(ghost, k):
            setattr(ghost, k, val)
    return ghost


def z_test(conv_a: int, n_a: int, conv_b: int, n_b: int) -> float | None:
    """Two-sided p-value for 'A and B convert at the same rate'. None when it can't be computed."""
    if n_a == 0 or n_b == 0:
        return None
    pooled = (conv_a + conv_b) / (n_a + n_b)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    if se == 0:
        return 1.0
    z = (conv_a / n_a - conv_b / n_b) / se
    return math.erfc(abs(z) / math.sqrt(2))


def stats(db: Session, test: AbTest) -> dict:
    goals = set(test.goal_outcomes or ["meeting"])
    rows = db.execute(
        select(AbAssignment.variant, AbAssignment.contact_id).where(AbAssignment.test_id == test.id)
    ).all()
    by_variant: dict[str, set] = {}
    for key, cid in rows:
        by_variant.setdefault(key, set()).add(cid)
    calls = db.execute(
        select(Call.contact_id, Call.status, Call.answered_at, Call.outcome).where(
            Call.campaign_id == test.campaign_id,
            Call.contact_id.in_(select(AbAssignment.contact_id).where(AbAssignment.test_id == test.id)),
        )
    ).all()
    per_contact: dict = {}
    for cid, st, answered_at, outcome in calls:
        d = per_contact.setdefault(cid, {"calls": 0, "reached": False, "converted": False})
        d["calls"] += 1
        if answered_at is not None and st == "completed":
            d["reached"] = True
        if outcome in goals:
            d["converted"] = True
    out = []
    for v in test.variants or []:
        ids = by_variant.get(v["key"], set())
        reached = sum(1 for c in ids if per_contact.get(c, {}).get("reached"))
        conv = sum(1 for c in ids if per_contact.get(c, {}).get("converted"))
        out.append(
            {
                "key": v["key"],
                "label": v.get("label") or "",
                "agent_id": v.get("agent_id"),
                "version": v.get("version"),
                "leads": len(ids),
                "calls": sum(per_contact.get(c, {}).get("calls", 0) for c in ids),
                "reached": reached,
                "converted": conv,
                "rate": round(conv / reached, 4) if reached else None,
            }
        )
    p = None
    if len(out) == 2:
        p = z_test(out[0]["converted"], out[0]["reached"], out[1]["converted"], out[1]["reached"])
    leader = None
    rated = [x for x in out if x["rate"] is not None]
    if len(rated) == 2 and rated[0]["rate"] != rated[1]["rate"]:
        leader = max(rated, key=lambda x: x["rate"])["key"]
    ready = all(x["reached"] >= test.min_per_variant for x in out) if out else False
    significant = p is not None and p < (1 - test.confidence)
    return {
        "variants": out,
        "p_value": round(p, 5) if p is not None else None,
        "leader": leader,
        "enough_data": ready,
        "significant": bool(significant and ready),
        "winner": test.winner,
    }


def decide(db: Session, test: AbTest, key: str, now: datetime, by: str) -> None:
    test.winner, test.status, test.decided_at, test.decided_by = key, "decided", now, by
    v = variant(test, key) or {}
    if test.apply_winner and v.get("agent_id"):
        camp = db.get(Campaign, test.campaign_id)
        if camp is not None and not v.get("version"):
            camp.agent_id = uuid.UUID(str(v["agent_id"]))


def evaluate(db: Session, test: AbTest, now: datetime) -> dict:
    s = stats(db, test)
    if test.status == "running" and test.auto_winner and s["significant"] and s["leader"]:
        decide(db, test, s["leader"], now, "auto")
        s["winner"] = test.winner
    return s
