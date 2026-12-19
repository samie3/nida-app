"""9.5 cost meter + 1.15 first-reply latency meter.

Cost of a call = AI spend reported by the voice worker for that call (every key report can carry the
`call_id`) + phone minutes x the org's `telecom_sar_per_minute`. Shown in SAR (USD x `usd_to_sar`).
Cost per meeting = spend / calls whose outcome is "meeting".

Latency = time from the moment the caller stops speaking to the first AI audio, measured in the voice
worker engine for every reply and posted once at the end of the call. Target: under 1.2 s.
"""

import math
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Call, CallMetric, Campaign, SmartSettings, UsageCost


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile (pct in 0..100)."""
    vals = sorted(int(v) for v in values if v is not None and v >= 0)
    if not vals:
        return None
    k = max(0, min(len(vals) - 1, math.ceil(pct / 100 * len(vals)) - 1))
    return vals[k]


def metric_row(db: Session, call_id: uuid.UUID) -> CallMetric:
    row = db.execute(select(CallMetric).where(CallMetric.call_id == call_id)).scalar_one_or_none()
    if row is None:
        row = CallMetric(call_id=call_id, latencies_ms=[], cost_parts={}, ai_cost_usd=Decimal("0"))
        db.add(row)
        db.flush()
    return row


def add_cost(db: Session, call_id: uuid.UUID, capability: str, cost_usd: float) -> None:
    if db.get(Call, call_id) is None or not cost_usd:
        return
    row = metric_row(db, call_id)
    row.ai_cost_usd = (row.ai_cost_usd or Decimal("0")) + Decimal(str(round(cost_usd, 6)))
    parts = dict(row.cost_parts or {})
    parts[capability] = round(float(parts.get(capability, 0)) + cost_usd, 6)
    row.cost_parts = parts


def record_latency(
    db: Session,
    call_id: uuid.UUID,
    latencies: list[int],
    first_greeting_ms: int | None,
    mode: str,
    provider: str,
    dialect: str | None = None,
) -> CallMetric:
    row = metric_row(db, call_id)
    vals = [max(0, min(int(x), 60_000)) for x in latencies[:500]]
    row.latencies_ms = vals
    row.first_greeting_ms = first_greeting_ms
    row.p50_ms, row.p95_ms = percentile(vals, 50), percentile(vals, 95)
    row.mode, row.provider = (mode or "")[:16], (provider or "")[:32]
    if dialect:
        row.dialect = dialect[:16]
    return row


def _sar(usd: Decimal | float, s: SmartSettings) -> float:
    return round(float(usd or 0) * float(s.usd_to_sar or Decimal("3.75")), 4)


def call_cost(db: Session, call: Call, s: SmartSettings) -> dict:
    row = db.execute(select(CallMetric).where(CallMetric.call_id == call.id)).scalar_one_or_none()
    ai_usd = float(row.ai_cost_usd) if row else 0.0
    minutes = round((call.duration_seconds or 0) / 60, 2)
    phone_sar = round(minutes * float(s.telecom_sar_per_minute or 0), 4)
    return {
        "ai_usd": round(ai_usd, 6),
        "ai_sar": _sar(ai_usd, s),
        "minutes": minutes,
        "phone_sar": phone_sar,
        "total_sar": round(_sar(ai_usd, s) + phone_sar, 4),
        "parts_usd": (row.cost_parts if row else {}) or {},
    }


def cost_summary(db: Session, s: SmartSettings, since: datetime, now: datetime) -> dict:
    calls = list(db.execute(select(Call).where(Call.created_at >= since)).scalars())
    ids = [c.id for c in calls]
    metric = {}
    if ids:
        metric = dict(
            db.execute(
                select(CallMetric.call_id, CallMetric.ai_cost_usd).where(CallMetric.call_id.in_(ids))
            ).all()
        )
    rate = float(s.telecom_sar_per_minute or 0)
    by_campaign: dict = {}
    total_ai_usd, total_minutes, meetings = 0.0, 0.0, 0
    for c in calls:
        ai = float(metric.get(c.id) or 0)
        mins = (c.duration_seconds or 0) / 60
        total_ai_usd += ai
        total_minutes += mins
        is_meeting = c.outcome == "meeting"
        meetings += int(is_meeting)
        key = str(c.campaign_id) if c.campaign_id else "none"
        b = by_campaign.setdefault(key, {"calls": 0, "minutes": 0.0, "ai_usd": 0.0, "meetings": 0})
        b["calls"] += 1
        b["minutes"] += mins
        b["ai_usd"] += ai
        b["meetings"] += int(is_meeting)
    names = {}
    camp_ids = [uuid.UUID(k) for k in by_campaign if k != "none"]
    if camp_ids:
        names = {
            str(i): n
            for i, n in db.execute(select(Campaign.id, Campaign.name).where(Campaign.id.in_(camp_ids)))
        }
    campaigns = []
    for key, b in by_campaign.items():
        total = _sar(b["ai_usd"], s) + b["minutes"] * rate
        campaigns.append(
            {
                "campaign_id": None if key == "none" else key,
                "name": names.get(key, ""),
                "calls": b["calls"],
                "minutes": round(b["minutes"], 2),
                "ai_sar": _sar(b["ai_usd"], s),
                "phone_sar": round(b["minutes"] * rate, 4),
                "total_sar": round(total, 4),
                "meetings": b["meetings"],
                "per_call_sar": round(total / b["calls"], 4) if b["calls"] else None,
                "per_meeting_sar": round(total / b["meetings"], 4) if b["meetings"] else None,
            }
        )
    campaigns.sort(key=lambda x: x["total_sar"], reverse=True)
    other_usd = float(
        db.execute(
            select(func.coalesce(func.sum(UsageCost.cost_usd), 0)).where(UsageCost.created_at >= since)
        ).scalar_one()
        or 0
    )
    call_total = _sar(total_ai_usd, s) + total_minutes * rate
    return {
        "since": since.isoformat(),
        "calls": len(calls),
        "minutes": round(total_minutes, 2),
        "ai_sar": _sar(total_ai_usd, s),
        "phone_sar": round(total_minutes * rate, 4),
        "total_sar": round(call_total, 4),
        "meetings": meetings,
        "per_call_sar": round(call_total / len(calls), 4) if calls else None,
        "per_meeting_sar": round(call_total / meetings, 4) if meetings else None,
        # All AI spend metered by the key manager in the period (calls, after-call AI, research, coaching...).
        "all_ai_sar": _sar(other_usd, s),
        "campaigns": campaigns,
        "telecom_sar_per_minute": rate,
        "usd_to_sar": float(s.usd_to_sar or 0),
    }


def latency_report(db: Session, s: SmartSettings, days: int, now: datetime) -> dict:
    since = now - timedelta(days=days)
    rows = list(
        db.execute(
            select(CallMetric, Call.created_at)
            .join(Call, Call.id == CallMetric.call_id)
            .where(Call.created_at >= since)
            .order_by(Call.created_at)
        ).all()
    )
    target = s.latency_target_ms or 1200
    every: list[int] = []
    by_mode: dict[str, list[int]] = {}
    by_day: dict[str, list[int]] = {}
    slow = []
    for m, created in rows:
        vals = list(m.latencies_ms or [])
        if not vals:
            continue
        every += vals
        by_mode.setdefault(m.mode or "unknown", []).extend(vals)
        by_day.setdefault(created.date().isoformat(), []).extend(vals)
        slow.append(
            {
                "call_id": str(m.call_id),
                "p95_ms": m.p95_ms,
                "p50_ms": m.p50_ms,
                "mode": m.mode,
                "provider": m.provider,
                "turns": len(vals),
                "at": created.isoformat(),
            }
        )
    slow.sort(key=lambda x: x["p95_ms"] or 0, reverse=True)
    under = sum(1 for v in every if v <= target)
    p95 = percentile(every, 95)
    return {
        "days": days,
        "target_ms": target,
        "calls": len(slow),
        "turns": len(every),
        "p50_ms": percentile(every, 50),
        "p95_ms": p95,
        "under_target": round(under / len(every), 4) if every else None,
        "meets_target": p95 is not None and p95 <= target,
        "by_mode": {
            k: {"p50_ms": percentile(v, 50), "p95_ms": percentile(v, 95), "turns": len(v)}
            for k, v in by_mode.items()
        },
        "by_day": [
            {"day": d, "p50_ms": percentile(v, 50), "p95_ms": percentile(v, 95), "turns": len(v)}
            for d, v in sorted(by_day.items())
        ],
        "slowest": slow[:10],
    }
