"""Platform-owner (super-admin) console.

Only users with `is_platform_owner` reach these endpoints (`require_platform_owner`). That flag is
separate from org roles: an org `owner` is NOT a platform owner, and no org-facing endpoint can set it
(only the first-run setup page and the CLI). Queries here use deliberately UNSCOPED sessions because the
console looks across every tenant; each one filters by the org id it was given.
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.billing import limits
from app.billing.plans import ensure_plans
from app.billing.providers import get_provider
from app.config import get_settings
from app.crypto import encrypt
from app.db import SessionLocal
from app.deps import TenantContext, require_platform_owner
from app.google import oauth
from app.models import (
    AuditLog,
    DemoRequest,
    GoogleConnection,
    Invoice,
    InvoiceStatus,
    Metric,
    Org,
    PaymentEvent,
    Plan,
    PlatformSetting,
    Role,
    Subscription,
    SubStatus,
    UsageRecord,
    User,
)
from app.provisioning import create_org, create_user
from app.routers.billing import InvoiceOut, PlanOut, summary_for
from app.schemas import OrgOut, PasswordMixin, clean
from app.search import like_contains
from app.text import Text

router = APIRouter(prefix="/platform", tags=["platform"])
Owner = Depends(require_platform_owner)


class NewOrgIn(PasswordMixin):
    name: Text = Field(min_length=1, max_length=200)
    locale: str = Field(default="ar", pattern="^(ar|en)$")
    owner_email: EmailStr
    owner_name: str = Field(default="", max_length=200)


class OrgRow(OrgOut):
    users: int = 0
    created_at: datetime | None = None
    plan_code: str | None = None
    status: str = limits.UNMANAGED
    minutes_used: int = 0
    suspended_reason: str | None = None
    signup_source: str = "admin"
    owner_email: str | None = None


class SuspendIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class SubscriptionIn(BaseModel):
    plan_code: str = Field(max_length=40)
    status: SubStatus | None = None
    interval: str | None = Field(default=None, pattern="^(month|year)$")
    trial_days: int | None = Field(default=None, ge=0, le=365)
    period_days: int | None = Field(default=None, ge=1, le=3660)
    limit_overrides: dict[str, int | None] | None = None


class PlanIn(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern="^[a-z0-9_-]+$")
    name_ar: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    description_ar: str = Field(default="", max_length=1000)
    description_en: str = Field(default="", max_length=1000)
    price_monthly: int | None = Field(default=None, ge=0)
    price_yearly: int | None = Field(default=None, ge=0)
    minutes: int | None = Field(default=None, ge=0)
    lines: int | None = Field(default=None, ge=0)
    seats: int | None = Field(default=None, ge=1)
    features: list[str] = Field(default_factory=list, max_length=40)
    trial_days: int = Field(default=0, ge=0, le=365)
    is_public: bool = True
    is_active: bool = True
    is_featured: bool = False
    sort: int = 0


class PlanPatch(BaseModel):
    name_ar: str | None = Field(default=None, max_length=120)
    name_en: str | None = Field(default=None, max_length=120)
    description_ar: str | None = Field(default=None, max_length=1000)
    description_en: str | None = Field(default=None, max_length=1000)
    price_monthly: int | None = Field(default=None, ge=0)
    price_yearly: int | None = Field(default=None, ge=0)
    minutes: int | None = Field(default=None, ge=0)
    lines: int | None = Field(default=None, ge=0)
    seats: int | None = Field(default=None, ge=1)
    features: list[str] | None = Field(default=None, max_length=40)
    trial_days: int | None = Field(default=None, ge=0, le=365)
    is_public: bool | None = None
    is_active: bool | None = None
    is_featured: bool | None = None
    sort: int | None = None


class PlanAdminOut(PlanOut):
    is_public: bool
    is_active: bool


class DemoOut(BaseModel):
    id: uuid.UUID
    name: str
    company: str
    email: str
    phone: str
    sector: str
    message: str
    locale: str
    status: str
    created_at: datetime


class DemoPatch(BaseModel):
    status: str = Field(pattern="^(new|contacted|closed)$")


def _log(db, ctx: TenantContext, org_id, action: str, **meta) -> None:
    """Platform actions are written into the *target* company's audit log, naming the platform user."""
    db.add(
        AuditLog(
            org_id=org_id,
            user_id=ctx.user.id,
            action=action,
            entity="org",
            entity_id=str(org_id),
            ip=ctx.ip,
            meta={"by_platform_owner": ctx.user.email, **meta},
        )
    )


def _get_org(db, org_id: uuid.UUID) -> Org:
    org = db.get(Org, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return org


@router.get("/overview")
def overview(_: TenantContext = Owner) -> dict:
    s = get_settings()
    now = datetime.now(UTC)
    with SessionLocal() as db:
        ensure_plans(db)
        db.commit()
        orgs = db.execute(select(func.count()).select_from(Org)).scalar_one()
        suspended = db.execute(
            select(func.count()).select_from(Org).where(Org.is_active.is_(False))
        ).scalar_one()
        signups_7 = db.execute(
            select(func.count()).select_from(Org).where(Org.created_at >= now - timedelta(days=7))
        ).scalar_one()
        signups_30 = db.execute(
            select(func.count()).select_from(Org).where(Org.created_at >= now - timedelta(days=30))
        ).scalar_one()
        by_status: dict[str, int] = {}
        mrr = 0
        for sub, plan in db.execute(select(Subscription, Plan).join(Plan, Plan.id == Subscription.plan_id)):
            st = limits.effective_status(sub, now)
            by_status[st] = by_status.get(st, 0) + 1
            if st == SubStatus.active.value:
                if sub.interval == "year" and plan.price_yearly:
                    mrr += plan.price_yearly // 12
                elif plan.price_monthly:
                    mrr += plan.price_monthly
        by_status[limits.UNMANAGED] = orgs - sum(by_status.values())
        minutes = db.execute(
            select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
                UsageRecord.metric == Metric.minutes.value, UsageRecord.period == limits.current_period()
            )
        ).scalar_one()
        revenue_30 = db.execute(
            select(func.coalesce(func.sum(Invoice.total), 0)).where(
                Invoice.status == InvoiceStatus.paid.value, Invoice.paid_at >= now - timedelta(days=30)
            )
        ).scalar_one()
        bad_webhooks = db.execute(
            select(func.count())
            .select_from(PaymentEvent)
            .where(
                PaymentEvent.created_at >= now - timedelta(days=1),
                PaymentEvent.outcome.in_(["mismatch", "unknown_invoice"]),
            )
        ).scalar_one()
        new_demos = db.execute(
            select(func.count()).select_from(DemoRequest).where(DemoRequest.status == "new")
        ).scalar_one()
        db_ok = True
        try:
            db.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            db_ok = False
    redis_ok = _redis_ok(s.redis_url)
    try:
        provider_ok = get_provider().configured()
    except Exception:  # noqa: BLE001
        provider_ok = False
    return {
        "orgs": orgs,
        "suspended": suspended,
        "signups_7d": signups_7,
        "signups_30d": signups_30,
        "by_status": by_status,
        "mrr": int(mrr),
        "revenue_30d": int(revenue_30),
        "minutes_this_month": int(minutes),
        "new_demo_requests": new_demos,
        "health": {
            "database": db_ok,
            "redis": redis_ok,
            "billing_provider": s.billing_provider,
            "billing_configured": provider_ok and not (s.billing_provider == "fake" and s.is_production),
            "mailer": s.mailer,
            "failed_webhooks_24h": bad_webhooks,
            "environment": s.app_env,
        },
    }


def _redis_ok(url: str) -> bool:
    try:
        import redis

        return bool(redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping())
    except Exception:  # noqa: BLE001
        return False


@router.get("/orgs", response_model=list[OrgRow])
def list_orgs(q: str = "", _: TenantContext = Owner):
    with SessionLocal() as db:
        counts = dict(db.execute(select(User.org_id, func.count()).group_by(User.org_id)).all())
        minutes = dict(
            db.execute(
                select(UsageRecord.org_id, func.sum(UsageRecord.quantity))
                .where(
                    UsageRecord.metric == Metric.minutes.value, UsageRecord.period == limits.current_period()
                )
                .group_by(UsageRecord.org_id)
            ).all()
        )
        subs = {
            sub.org_id: (sub, code)
            for sub, code in db.execute(
                select(Subscription, Plan.code).join(Plan, Plan.id == Subscription.plan_id)
            ).all()
        }
        owners: dict = {}
        for org_id, email in db.execute(
            select(User.org_id, User.email).where(User.role == Role.owner.value).order_by(User.created_at)
        ).all():
            owners.setdefault(org_id, email)
        stmt = select(Org).order_by(Org.created_at.desc())
        if q.strip():
            stmt = stmt.where(Org.name.ilike(like_contains(q.strip()[:100])))
        out = []
        for o in db.execute(stmt).scalars():
            sub, code = subs.get(o.id, (None, None))
            out.append(
                OrgRow(
                    **OrgOut.model_validate(o).model_dump(),
                    users=counts.get(o.id, 0),
                    created_at=o.created_at,
                    plan_code=code,
                    status=limits.effective_status(sub),
                    minutes_used=int(minutes.get(o.id) or 0),
                    suspended_reason=o.suspended_reason,
                    signup_source=o.signup_source,
                    owner_email=owners.get(o.id),
                )
            )
        return out


@router.get("/orgs/{org_id}")
def org_detail(org_id: uuid.UUID, _: TenantContext = Owner) -> dict:
    with SessionLocal() as db:
        org = _get_org(db, org_id)
        users = (
            db.execute(select(User).where(User.org_id == org_id).order_by(User.created_at)).scalars().all()
        )
        invoices = db.execute(
            select(Invoice).where(Invoice.org_id == org_id).order_by(Invoice.created_at.desc()).limit(20)
        ).scalars()
        audit_rows = db.execute(
            select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.created_at.desc()).limit(25)
        ).scalars()
        return {
            "org": OrgOut.model_validate(org).model_dump(mode="json")
            | {
                "created_at": org.created_at,
                "suspended_at": org.suspended_at,
                "suspended_reason": org.suspended_reason,
                "signup_source": org.signup_source,
            },
            "users": [
                {
                    "id": str(u.id),
                    "email": u.email,
                    "full_name": u.full_name,
                    "role": u.role,
                    "is_active": u.is_active,
                    "email_verified": u.email_verified_at is not None,
                    "last_login_at": u.last_login_at,
                }
                for u in users
            ],
            "billing": summary_for(db, org_id),
            "invoices": [InvoiceOut.model_validate(i).model_dump(mode="json") for i in invoices],
            "audit": [
                {"action": a.action, "created_at": a.created_at, "meta": a.meta, "ip": a.ip}
                for a in audit_rows
            ],
        }


@router.post("/orgs", response_model=OrgOut, status_code=201)
def new_org(body: NewOrgIn, _: TenantContext = Owner):
    with SessionLocal() as db:
        try:
            org = create_org(db, name=clean(body.name) or "Company", locale=body.locale)
            create_user(
                db,
                org=org,
                email=body.owner_email,
                password=body.password,
                full_name=clean(body.owner_name) or "",
                role=Role.owner,
            )
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from exc
        return OrgOut.model_validate(org)


def _set_active(db, ctx: TenantContext, org: Org, active: bool, reason: str = "") -> None:
    if org.id == ctx.org_id and not active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot_disable_own_org")
    org.is_active = active
    if active:
        org.suspended_at, org.suspended_reason = None, None
    else:
        org.suspended_at, org.suspended_reason = datetime.now(UTC), (clean(reason) or None)
    _log(
        db, ctx, org.id, "platform.unsuspend" if active else "platform.suspend", reason=clean(reason) or None
    )


@router.patch("/orgs/{org_id}", response_model=OrgOut)
def set_org_active(org_id: uuid.UUID, is_active: bool, ctx: TenantContext = Owner):
    with SessionLocal() as db:
        org = _get_org(db, org_id)
        _set_active(db, ctx, org, is_active)
        db.commit()
        return OrgOut.model_validate(org)


@router.post("/orgs/{org_id}/suspend", response_model=OrgOut)
def suspend(org_id: uuid.UUID, body: SuspendIn, ctx: TenantContext = Owner):
    with SessionLocal() as db:
        org = _get_org(db, org_id)
        _set_active(db, ctx, org, False, body.reason)
        db.commit()
        return OrgOut.model_validate(org)


@router.post("/orgs/{org_id}/unsuspend", response_model=OrgOut)
def unsuspend(org_id: uuid.UUID, ctx: TenantContext = Owner):
    with SessionLocal() as db:
        org = _get_org(db, org_id)
        _set_active(db, ctx, org, True)
        db.commit()
        return OrgOut.model_validate(org)


@router.put("/orgs/{org_id}/subscription")
def set_subscription(org_id: uuid.UUID, body: SubscriptionIn, ctx: TenantContext = Owner) -> dict:
    """Change a company's plan by hand (sales deals, extensions, comps). Logged in its audit trail."""
    if body.limit_overrides and set(body.limit_overrides) - {m.value for m in Metric}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_metric")
    with SessionLocal() as db:
        org = _get_org(db, org_id)
        ensure_plans(db)
        plan = db.execute(select(Plan).where(Plan.code == body.plan_code)).scalar_one_or_none()
        if plan is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "plan_not_found")
        sub = limits.subscription_for(db, org.id)
        now = datetime.now(UTC)
        if sub is None:
            sub = Subscription(org_id=org.id, plan_id=plan.id, limit_overrides={}, current_period_start=now)
            db.add(sub)
        sub.plan_id = plan.id
        if body.interval:
            sub.interval = body.interval
        if body.status is not None:
            sub.status = body.status.value
        if body.trial_days is not None:
            sub.status = SubStatus.trialing.value
            sub.trial_ends_at = now + timedelta(days=body.trial_days)
        if body.period_days is not None:
            sub.status = body.status.value if body.status else SubStatus.active.value
            sub.current_period_start = now
            sub.current_period_end = now + timedelta(days=body.period_days)
            sub.cancel_at_period_end = False
        if body.limit_overrides is not None:
            sub.limit_overrides = dict(body.limit_overrides)
        _log(db, ctx, org.id, "platform.plan_changed", **body.model_dump(mode="json", exclude_none=True))
        db.commit()
        return summary_for(db, org.id)


@router.get("/plans", response_model=list[PlanAdminOut])
def all_plans(_: TenantContext = Owner):
    with SessionLocal() as db:
        ensure_plans(db)
        db.commit()
        return db.execute(select(Plan).order_by(Plan.sort, Plan.code)).scalars().all()


@router.post("/plans", response_model=PlanAdminOut, status_code=201)
def create_plan(body: PlanIn, _: TenantContext = Owner):
    with SessionLocal() as db:
        ensure_plans(db)
        plan = Plan(**body.model_dump())
        db.add(plan)
        try:
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "plan_exists") from exc
        return PlanAdminOut.model_validate(plan)


@router.patch("/plans/{code}", response_model=PlanAdminOut)
def update_plan(code: str, body: PlanPatch, _: TenantContext = Owner):
    with SessionLocal() as db:
        ensure_plans(db)
        plan = db.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none()
        if plan is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        # exclude_unset keeps explicit nulls: null limit = unlimited, null price = contact sales.
        for key, value in body.model_dump(exclude_unset=True).items():
            setattr(plan, key, value)
        db.commit()
        return PlanAdminOut.model_validate(plan)


@router.get("/demo-requests", response_model=list[DemoOut])
def demo_requests(_: TenantContext = Owner):
    with SessionLocal() as db:
        rows = db.execute(select(DemoRequest).order_by(DemoRequest.created_at.desc()).limit(200)).scalars()
        return [DemoOut.model_validate(r, from_attributes=True) for r in rows]


@router.patch("/demo-requests/{req_id}", response_model=DemoOut)
def update_demo(req_id: uuid.UUID, body: DemoPatch, _: TenantContext = Owner):
    with SessionLocal() as db:
        row = db.get(DemoRequest, req_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        row.status = body.status
        db.commit()
        return DemoOut.model_validate(row, from_attributes=True)


@router.get("/payments")
def payment_events(_: TenantContext = Owner) -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(select(PaymentEvent).order_by(PaymentEvent.created_at.desc()).limit(100)).scalars()
        return [
            {
                "id": str(e.id),
                "provider": e.provider,
                "event_id": e.event_id,
                "type": e.type,
                "outcome": e.outcome,
                "org_id": str(e.org_id) if e.org_id else None,
                "created_at": e.created_at,
            }
            for e in rows
        ]


# ------------------------------------------------------------------ platform-wide Google OAuth client
class GoogleClientIn(BaseModel):
    client_id: str = Field(min_length=20, max_length=300)
    client_secret: str | None = Field(default=None, max_length=300)

    @field_validator("client_id")
    @classmethod
    def _cid(cls, v: str) -> str:
        from app.routers.google import CLIENT_ID_RE

        v = v.strip()
        if not CLIENT_ID_RE.match(v):
            raise ValueError("invalid_google_client_id")
        return v

    @field_validator("client_secret")
    @classmethod
    def _secret(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        if len(v) < 10 or any(ch.isspace() for ch in v):
            raise ValueError("invalid_google_client_secret")
        return v


def _google_row(db) -> PlatformSetting | None:
    return db.execute(
        select(PlatformSetting).where(PlatformSetting.key == oauth.PLATFORM_KEY)
    ).scalar_one_or_none()


def _google_out(db) -> dict:
    cid, _, source = oauth.platform_client(db)
    row = _google_row(db)
    conf = get_settings()
    connected = db.execute(
        select(func.count()).select_from(GoogleConnection).where(GoogleConnection.status == "connected")
    ).scalar_one()
    return {
        "configured": bool(source),
        "source": source,  # console | env | ""
        "client_id": cid,
        "from_env": bool(conf.google_client_id and conf.google_client_secret),
        "redirect_uris": oauth.redirect_uris(),
        "js_origin": conf.app_url.rstrip("/"),
        "companies_connected": connected,
        "updated_at": row.updated_at if row else None,
    }


@router.get("/settings/google")
def google_settings(_: TenantContext = Owner) -> dict:
    with SessionLocal() as db:
        return _google_out(db)


@router.put("/settings/google")
def save_google_settings(body: GoogleClientIn, ctx: TenantContext = Owner) -> dict:
    with SessionLocal() as db:
        row = _google_row(db)
        if row is None:
            if not body.client_secret:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_google_client_secret")
            row = PlatformSetting(key=oauth.PLATFORM_KEY, value={})
            db.add(row)
        if body.client_secret:
            row.encrypted_secret = encrypt(body.client_secret)
        elif not row.encrypted_secret:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_google_client_secret")
        row.value = {"client_id": body.client_id}
        _log(db, ctx, ctx.org.id, "platform.google_client_saved")
        db.commit()
        return _google_out(db)


@router.delete("/settings/google")
def remove_google_settings(ctx: TenantContext = Owner) -> dict:
    with SessionLocal() as db:
        row = _google_row(db)
        if row is not None:
            db.delete(row)
            _log(db, ctx, ctx.org.id, "platform.google_client_removed")
            db.commit()
        return _google_out(db)
