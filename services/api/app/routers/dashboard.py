"""Home screen numbers."""

from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from app import clock
from app.calls.dialer import local_day_start
from app.deps import CanView, TenantContext
from app.models import (
    ApiKey,
    BusinessProfile,
    Call,
    Callback,
    Consent,
    Contact,
    DncEntry,
    GoogleConnection,
    KnowledgeDoc,
    Meeting,
    PipelineStage,
    ProductService,
    TeamMember,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def summary(ctx: TenantContext = CanView) -> dict:
    db = ctx.db

    def count(model, *where) -> int:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()

    week_ago = clock.now() - timedelta(days=7)
    day_start = local_day_start(ctx.org, clock.now())
    stages = db.execute(
        select(PipelineStage.id, PipelineStage.name, PipelineStage.key, func.count(Contact.id))
        .outerjoin(Contact, Contact.stage_id == PipelineStage.id)
        .group_by(PipelineStage.id)
        .order_by(PipelineStage.position)
    ).all()
    profile = db.execute(select(BusinessProfile)).scalar_one_or_none()
    consented = db.execute(
        select(func.count(func.distinct(Consent.contact_id))).where(Consent.status == "granted")
    ).scalar_one()
    checklist = {
        "profile": bool(profile and profile.description and profile.sector),
        "products": count(ProductService) > 0,
        "knowledge": count(KnowledgeDoc) > 0,
        "team": count(TeamMember) > 0,
        "leads": count(Contact) > 0,
        "keys": count(ApiKey) > 0,
    }
    return {
        "contacts": count(Contact),
        "new_this_week": count(Contact, Contact.created_at >= week_ago),
        "with_consent": consented,
        "dnc": count(DncEntry),
        "stages": [{"id": str(s), "key": k, "name": n, "count": c} for s, n, k, c in stages],
        "checklist": checklist,
        "calls_today": count(Call, Call.created_at >= day_start),
        "answered_today": count(Call, Call.created_at >= day_start, Call.answered_at.is_not(None)),
        "meetings_booked": _meetings_booked(db, day_start),
        "meetings_today": count(
            Meeting,
            Meeting.status == "booked",
            Meeting.starts_at >= day_start,
            Meeting.starts_at < day_start + timedelta(days=1),
        ),
        "callbacks_pending": count(Callback, Callback.status == "pending"),
        "calendar_connected": _calendar_connected(db),
    }


def _calendar_connected(db) -> bool:
    conn = db.execute(select(GoogleConnection)).scalar_one_or_none()
    return bool(conn and conn.status == "connected" and "calendar" in (conn.features or []))


def _meetings_booked(db, day_start) -> int:
    """Meetings booked today: calendar bookings by the AI or the team, plus calls that ended in a meeting
    without a calendar entry (so nothing is counted twice)."""
    booked = db.execute(
        select(func.count()).where(
            Meeting.created_at >= day_start,
            Meeting.booked_by.in_(("ai", "user", "automation")),
            Meeting.status == "booked",
        )
    ).scalar_one()
    linked = select(Meeting.call_id).where(Meeting.call_id.is_not(None))
    calls = db.execute(
        select(func.count()).where(
            Call.created_at >= day_start, Call.outcome == "meeting", Call.id.not_in(linked)
        )
    ).scalar_one()
    return booked + calls
