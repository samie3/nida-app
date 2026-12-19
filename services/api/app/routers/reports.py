"""Reports: calls, connect rate, outcomes, bookings, messages and cost, with filters and export."""

import csv
import io
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.deps import CanView, TenantContext
from app.models import Agent, Call, Campaign, Contact, Meeting, Message, Org, SimLine, UsageCost

router = APIRouter(prefix="/reports", tags=["reports"])

ANSWERED = Call.answered_at.is_not(None)
USD_TO_SAR = Decimal("3.75")


def _range(org: Org, start: date | None, end: date | None) -> tuple[datetime, datetime, date, date]:
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    today = datetime.now(tz).date()
    end = end or today
    start = start or end - timedelta(days=29)
    if start > end:
        start, end = end, start
    if (end - start).days > 366:
        start = end - timedelta(days=366)
    return (
        datetime.combine(start, time(0), tz),
        datetime.combine(end + timedelta(days=1), time(0), tz),
        start,
        end,
    )


def _call_filters(lo, hi, campaign_id, agent_id, line_id):
    f = [Call.created_at >= lo, Call.created_at < hi]
    if campaign_id:
        f.append(Call.campaign_id == campaign_id)
    if agent_id:
        f.append(Call.agent_id == agent_id)
    if line_id:
        f.append(Call.line_id == line_id)
    return f


def _rate(a: int, b: int) -> float:
    return round(a / b, 4) if b else 0.0


def overview_data(
    db: Session,
    org: Org,
    start: date | None,
    end: date | None,
    campaign_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    line_id: uuid.UUID | None = None,
) -> dict:
    lo, hi, d0, d1 = _range(org, start, end)
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    f = _call_filters(lo, hi, campaign_id, agent_id, line_id)
    total, answered, talk, out_n, in_n = db.execute(
        select(
            func.count(),
            func.count(case((ANSWERED, 1))),
            func.coalesce(func.sum(Call.duration_seconds), 0),
            func.count(case((Call.direction == "out", 1))),
            func.count(case((Call.direction == "in", 1))),
        ).where(*f)
    ).one()
    outcomes = dict(
        db.execute(
            select(Call.outcome, func.count()).where(*f, Call.outcome.is_not(None)).group_by(Call.outcome)
        ).all()
    )
    statuses = dict(db.execute(select(Call.status, func.count()).where(*f).group_by(Call.status)).all())

    # Per day (org-local days).
    day_col = func.date(func.timezone(org.timezone or "Asia/Riyadh", Call.created_at))
    per_day = {
        str(d): (n, a)
        for d, n, a in db.execute(
            select(day_col, func.count(), func.count(case((ANSWERED, 1)))).where(*f).group_by(day_col)
        ).all()
    }
    mday = func.date(func.timezone(org.timezone or "Asia/Riyadh", Meeting.created_at))
    meetings_day = dict(
        db.execute(
            select(mday, func.count())
            .where(Meeting.created_at >= lo, Meeting.created_at < hi, Meeting.status != "canceled")
            .group_by(mday)
        ).all()
    )
    days = []
    d = d0
    while d <= d1:
        n, a = per_day.get(str(d), (0, 0))
        days.append({"date": str(d), "calls": n, "answered": a, "meetings": meetings_day.get(d, 0)})
        d += timedelta(days=1)

    def breakdown(col, model, name_col):
        rows = db.execute(
            select(
                col,
                func.count(),
                func.count(case((ANSWERED, 1))),
                func.count(case((Call.outcome == "meeting", 1))),
                func.coalesce(func.sum(Call.duration_seconds), 0),
            )
            .where(*f, col.is_not(None))
            .group_by(col)
        ).all()
        names = (
            dict(db.execute(select(model.id, name_col).where(model.id.in_([r[0] for r in rows]))).all())
            if rows
            else {}
        )
        return sorted(
            [
                {
                    "id": str(k),
                    "name": names.get(k, ""),
                    "calls": n,
                    "answered": a,
                    "connect_rate": _rate(a, n),
                    "meetings": m,
                    "talk_seconds": int(t),
                }
                for k, n, a, m, t in rows
            ],
            key=lambda r: -r["calls"],
        )

    meetings_booked = db.execute(
        select(func.count())
        .select_from(Meeting)
        .where(Meeting.created_at >= lo, Meeting.created_at < hi, Meeting.status != "canceled")
    ).scalar_one()
    meetings_by_ai = db.execute(
        select(func.count())
        .select_from(Meeting)
        .where(
            Meeting.created_at >= lo,
            Meeting.created_at < hi,
            Meeting.status != "canceled",
            Meeting.booked_by == "ai",
        )
    ).scalar_one()
    msgs = db.execute(
        select(Message.channel, Message.direction, Message.status, func.count())
        .where(Message.created_at >= lo, Message.created_at < hi)
        .group_by(Message.channel, Message.direction, Message.status)
    ).all()
    empty = {"sent": 0, "failed": 0, "blocked": 0, "received": 0, "delivered": 0, "read": 0}
    messages: dict[str, dict] = {c: dict(empty) for c in ("sms", "whatsapp", "email")}
    for channel, direction, st, n in msgs:
        bucket = messages.setdefault(channel, {})
        if direction == "in":
            bucket["received"] = bucket.get("received", 0) + n
        else:
            key = "sent" if st in ("sent", "delivered", "read") else st
            bucket[key] = bucket.get(key, 0) + n
            if st in ("delivered", "read"):
                bucket[st] = bucket.get(st, 0) + n
    costs = db.execute(
        select(UsageCost.provider, func.coalesce(func.sum(UsageCost.cost_usd), 0), func.count())
        .where(UsageCost.created_at >= lo, UsageCost.created_at < hi)
        .group_by(UsageCost.provider)
    ).all()
    cost_rows = sorted(
        [
            {
                "provider": p,
                "cost_usd": float(c),
                "cost_sar": float((Decimal(c) * USD_TO_SAR).quantize(Decimal("0.01"))),
                "requests": n,
            }
            for p, c, n in costs
        ],
        key=lambda r: -r["cost_usd"],
    )
    total_usd = sum(r["cost_usd"] for r in cost_rows)
    new_contacts = db.execute(
        select(func.count()).select_from(Contact).where(Contact.created_at >= lo, Contact.created_at < hi)
    ).scalar_one()
    _ = tz
    return {
        "range": {"start": str(d0), "end": str(d1), "timezone": org.timezone},
        "totals": {
            "calls": total,
            "answered": answered,
            "connect_rate": _rate(answered, total),
            "outbound": out_n,
            "inbound": in_n,
            "talk_seconds": int(talk),
            "avg_talk_seconds": int(talk / answered) if answered else 0,
            "meetings": meetings_booked,
            "meetings_by_ai": meetings_by_ai,
            "meeting_rate": _rate(outcomes.get("meeting", 0), answered),
            "new_contacts": new_contacts,
            "cost_usd": round(total_usd, 4),
            "cost_sar": round(total_usd * float(USD_TO_SAR), 2),
            "cost_per_meeting_sar": round(total_usd * float(USD_TO_SAR) / meetings_booked, 2)
            if meetings_booked
            else None,
        },
        "outcomes": outcomes,
        "statuses": statuses,
        "days": days,
        "by_campaign": breakdown(Call.campaign_id, Campaign, Campaign.name),
        "by_agent": breakdown(Call.agent_id, Agent, Agent.name),
        "by_line": breakdown(Call.line_id, SimLine, SimLine.name),
        "messages": messages,
        "costs": cost_rows,
    }


@router.get("/overview")
def overview(
    ctx: TenantContext = CanView,
    start: date | None = None,
    end: date | None = None,
    campaign_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    line_id: uuid.UUID | None = None,
) -> dict:
    return overview_data(ctx.db, ctx.org, start, end, campaign_id, agent_id, line_id)


@router.get("/filters")
def filters(ctx: TenantContext = CanView) -> dict:
    db = ctx.db
    return {
        "campaigns": [
            {"id": str(i), "name": n}
            for i, n in db.execute(select(Campaign.id, Campaign.name).order_by(Campaign.name))
        ],
        "agents": [
            {"id": str(i), "name": n}
            for i, n in db.execute(select(Agent.id, Agent.name).order_by(Agent.name))
        ],
        "lines": [
            {"id": str(i), "name": n}
            for i, n in db.execute(select(SimLine.id, SimLine.name).order_by(SimLine.name))
        ],
    }


CALL_COLUMNS = ["date", "time", "direction", "status", "outcome", "sentiment", "contact", "phone", "campaign",
                "agent", "line", "duration_seconds", "summary"]  # fmt: skip


def _call_rows(db: Session, org: Org, lo, hi, f) -> list[list]:
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    q = (
        select(Call, Contact.full_name, Campaign.name, Agent.name, SimLine.name)
        .outerjoin(Contact, Contact.id == Call.contact_id)
        .outerjoin(Campaign, Campaign.id == Call.campaign_id)
        .outerjoin(Agent, Agent.id == Call.agent_id)
        .outerjoin(SimLine, SimLine.id == Call.line_id)
        .where(*f)
        .order_by(Call.created_at)
        .limit(50_000)
    )
    out = []
    for c, contact, camp, agent, line in db.execute(q).all():
        local = c.created_at.astimezone(tz)
        row = [
            f"{local:%Y-%m-%d}",
            f"{local:%H:%M}",
            c.direction,
            c.status,
            c.outcome or "",
            c.sentiment or "",
        ]
        row += [contact or "", c.remote_number, camp or "", agent or "", line or "", c.duration_seconds]
        out.append([*row, (c.summary or "").replace("\n", " ")])
    return out


def _safe(v):
    """CSV/Excel formula injection guard."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") and not v[1:2].isdigit():
        return "'" + v
    return v


@router.get("/export")
def export(
    ctx: TenantContext = CanView,
    kind: str = Query("calls", pattern="^(calls|summary)$"),
    format: str = Query("csv", pattern="^(csv|xlsx)$"),  # noqa: A002
    start: date | None = None,
    end: date | None = None,
    campaign_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    line_id: uuid.UUID | None = None,
):
    lo, hi, d0, d1 = _range(ctx.org, start, end)
    if kind == "calls":
        header = CALL_COLUMNS
        rows = _call_rows(ctx.db, ctx.org, lo, hi, _call_filters(lo, hi, campaign_id, agent_id, line_id))
    else:
        data = overview_data(ctx.db, ctx.org, start, end, campaign_id, agent_id, line_id)
        header = ["date", "calls", "answered", "connect_rate", "meetings"]
        rows = [
            [d["date"], d["calls"], d["answered"], _rate(d["answered"], d["calls"]), d["meetings"]]
            for d in data["days"]
        ]
    name = f"nida-{kind}-{d0}-{d1}"
    if format == "csv":
        buf = io.StringIO()
        buf.write("\ufeff")  # Excel opens UTF-8 (Arabic) correctly with a BOM
        w = csv.writer(buf)
        w.writerow(header)
        for r in rows:
            w.writerow([_safe(v) for v in r])
        return Response(
            buf.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
        )
    from openpyxl import Workbook

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(kind)
    ws.append(header)
    for r in rows:
        ws.append([_safe(v) for v in r])
    out = io.BytesIO()
    wb.save(out)
    return Response(
        out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'},
    )


def daily_summary_text(db: Session, org: Org, day: date) -> str:
    """Short plain-text summary for the daily WhatsApp / email report."""
    data = overview_data(db, org, day, day)
    t = data["totals"]
    o = data["outcomes"]
    m = data["messages"]
    sent = sum(v.get("sent", 0) for v in m.values())
    if (org.locale or "ar") == "en":
        return (
            f"{org.name} – daily report {day}\n"
            f"Calls: {t['calls']} (answered {t['answered']}, {round(t['connect_rate'] * 100)}%)\n"
            f"Meetings booked: {t['meetings']} · Interested: {o.get('interested', 0)}"
            f" · Callbacks: {o.get('callback', 0)}\n"
            f"Messages sent: {sent} · New leads: {t['new_contacts']}\n"
            f"Cost: {t['cost_sar']} SAR"
        )
    return (
        f"{org.name} – التقرير اليومي {day}\n"
        f"المكالمات: {t['calls']} (ردّ {t['answered']}، {round(t['connect_rate'] * 100)}٪)\n"
        f"مواعيد محجوزة: {t['meetings']} · مهتمون: {o.get('interested', 0)}"
        f" · معاودة اتصال: {o.get('callback', 0)}\n"
        f"رسائل مرسلة: {sent} · عملاء جدد: {t['new_contacts']}\n"
        f"التكلفة: {t['cost_sar']} ر.س"
    )
