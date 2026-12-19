"""Team logins inside one org (owner/admin manage them)."""

import uuid

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import audit
from app.billing import limits
from app.deps import CanAdmin, CanView, TenantContext
from app.models import ROLE_RANK, Metric, Role, User
from app.provisioning import create_user
from app.schemas import NewUser, UserOut, clean

router = APIRouter(prefix="/users", tags=["users"])


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    role: Role | None = None
    is_active: bool | None = None


@router.get("", response_model=list[UserOut])
def list_users(ctx: TenantContext = CanView):
    return ctx.db.execute(select(User).order_by(User.created_at)).scalars().all()


@router.post("", response_model=UserOut, status_code=201)
def add_user(body: NewUser, ctx: TenantContext = CanAdmin):
    # Nobody can grant a role higher than their own.
    if ROLE_RANK[body.role] > ROLE_RANK[ctx.role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient_role")
    limits.check(ctx.db, ctx.org_id, Metric.seats.value)  # plan seat limit (402 when full)
    try:
        user = create_user(
            ctx.db,
            org=ctx.org,
            email=body.email,
            password=body.password,
            full_name=body.full_name,
            role=body.role,
        )
        audit(ctx.db, ctx, "user.created", "user", user.id, role=body.role.value)
        ctx.db.commit()
    except IntegrityError as exc:  # emails are unique across the whole platform
        ctx.db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from exc
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserPatch, ctx: TenantContext = CanAdmin):
    user = ctx.db.get(User, user_id)  # tenant filter applies: other orgs' users are invisible
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if ROLE_RANK[Role(user.role)] > ROLE_RANK[ctx.role]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient_role")
    if body.role is not None:
        if ROLE_RANK[body.role] > ROLE_RANK[ctx.role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient_role")
        if user.id == ctx.user.id and body.role != Role(user.role):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot_change_own_role")
        user.role = body.role.value
    if body.is_active is not None:
        if user.id == ctx.user.id and not body.is_active:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot_disable_self")
        if body.is_active and not user.is_active:
            limits.check(ctx.db, ctx.org_id, Metric.seats.value)  # re-activating takes a seat
        user.is_active = body.is_active
        user.token_version += 1
    if body.full_name is not None:
        user.full_name = clean(body.full_name) or ""
    audit(ctx.db, ctx, "user.updated", "user", user.id, **body.model_dump(exclude_none=True, mode="json"))
    ctx.db.commit()
    return user
