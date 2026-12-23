"""Org settings, feature switches and the audit log."""

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.audit import audit
from app.deps import CanAdmin, CanView, TenantContext
from app.models import AuditLog, FeatureFlag, User
from app.schemas import ORM, OrgOut, clean
from app.text import Text

router = APIRouter(prefix="/settings", tags=["settings"])


class FlagOut(ORM):
    key: str
    enabled: bool


class FlagIn(BaseModel):
    enabled: bool


class OrgPatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=200)
    locale: str | None = Field(default=None, pattern="^(ar|en)$")
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        if v is None:
            return v
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("invalid_timezone") from exc
        return v


class AuditOut(ORM):
    action: str
    entity: str
    entity_id: str | None
    meta: dict
    ip: str | None
    created_at: datetime
    user_email: str | None = None


@router.get("/features", response_model=list[FlagOut])
def list_features(ctx: TenantContext = CanView):
    return ctx.db.execute(select(FeatureFlag).order_by(FeatureFlag.key)).scalars().all()


@router.put("/features/{key}", response_model=FlagOut)
def set_feature(key: str, body: FlagIn, ctx: TenantContext = CanAdmin):
    flag = ctx.db.execute(select(FeatureFlag).where(FeatureFlag.key == key)).scalar_one_or_none()
    if flag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    flag.enabled = body.enabled
    audit(ctx.db, ctx, "feature.updated", "feature_flag", key, enabled=body.enabled)
    ctx.db.commit()
    return flag


@router.get("/org", response_model=OrgOut)
def get_org(ctx: TenantContext = CanView):
    return ctx.org


@router.patch("/org", response_model=OrgOut)
def patch_org(body: OrgPatch, ctx: TenantContext = CanAdmin):
    if body.name is not None:
        ctx.org.name = clean(body.name) or ctx.org.name
    if body.locale is not None:
        ctx.org.locale = body.locale
    if body.timezone is not None:
        ctx.org.timezone = body.timezone
    audit(ctx.db, ctx, "org.updated", "org", ctx.org_id, **body.model_dump(exclude_none=True))
    ctx.db.commit()
    return ctx.org


@router.get("/audit", response_model=list[AuditOut])
def audit_log(ctx: TenantContext = CanAdmin, limit: int = Query(50, ge=1, le=500)):
    rows = ctx.db.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()
    return [
        AuditOut(**AuditOut.model_validate(a).model_dump(exclude={"user_email"}), user_email=e)
        for a, e in rows
    ]
